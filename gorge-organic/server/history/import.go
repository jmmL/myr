package history

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/adams-shaun/gorge/server/protocol"
)

// Import is what an exported file added.
type Import struct {
	Added   int `json:"added"`   // games
	Known   int `json:"known"`   // games that were here already
	Lessons int `json:"lessons"` // turning points added to those
}

// ErrFile is a file that is no exported history, or one this version can't read.
var ErrFile = errors.New("not an exported history")

// gameID is an id that is also safe as a folder's name.
var gameID = regexp.MustCompile(`^[A-Za-z0-9_-]{1,64}$`)

// Import adds the games of a file that the web version exported. A game that is here already stays as it is, and gets
// only the turning points it lacks. What was read before a fault in the file stays. The file can come slowly, so nothing
// waits for it: the history is held for one game at a time.
func (s *Store) Import(r io.Reader) (out Import, err error) {
	at, err := s.ids()
	if err != nil {
		return out, err
	}
	d := json.NewDecoder(r)
	if t, err := d.Token(); err != nil || t != json.Delim('{') {
		return out, ErrFile
	}
	named := false
	for d.More() {
		key, err := d.Token()
		if err != nil {
			return out, fmt.Errorf("%w: %v", ErrFile, err)
		}
		if key != "games" {
			var v any
			if err := d.Decode(&v); err != nil {
				return out, fmt.Errorf("%w: %v", ErrFile, err)
			}
			named = named || key == "battlesphere" && v == "history"
			if key == "format" && v != float64(Format) {
				return out, fmt.Errorf("%w of this version", ErrFile)
			}
			continue
		}
		if t, err := d.Token(); !named || err != nil || t != json.Delim('[') {
			return out, ErrFile
		}
		for d.More() { // one game at a time: a file can be large
			var g map[string]json.RawMessage
			if err := d.Decode(&g); err != nil {
				return out, fmt.Errorf("%w: %v", ErrFile, err)
			}
			if err := s.add(g, at, &out); err != nil {
				return out, err
			}
		}
		if _, err := d.Token(); err != nil {
			return out, fmt.Errorf("%w: %v", ErrFile, err)
		}
	}
	if _, err := d.Token(); err != nil || !named {
		return out, ErrFile
	}
	return out, nil
}

// ids are the folders of the games by id, unfinished ones too.
func (s *Store) ids() (map[string]string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	dirs, err := s.folders()
	at := map[string]string{}
	for _, dir := range dirs {
		var row Row
		if readJSON(filepath.Join(dir, playedFile), &row) == nil {
			at[row.text("id")] = dir
		}
	}
	return at, err
}

// record is a game's files, as text. Undone is empty for a game without an undo, or from before they were kept.
type record struct {
	JSON    string `json:"json"`
	Intents string `json:"intents"`
	Events  string `json:"events"`
	Undone  string `json:"undone"`
}

// add keeps one game of a file, or its turning points if the game is here.
func (s *Store) add(g map[string]json.RawMessage, at map[string]string, out *Import) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	var rec *record
	var lessons []map[string]json.RawMessage
	for key, into := range map[string]any{"record": &rec, "lessons": &lessons} {
		if v, ok := g[key]; ok {
			if err := json.Unmarshal(v, into); err != nil {
				return fmt.Errorf("%w: %v", ErrFile, err)
			}
		}
		delete(g, key)
	}
	b, err := json.Marshal(g)
	if err != nil {
		return err
	}
	var row Row
	if err := json.Unmarshal(b, &row); err != nil {
		return err
	}
	id := row.text("id")
	if !gameID.MatchString(id) || row.text("result") == "" || row.text("ended") == "" {
		return fmt.Errorf("%w: a game without an id, a result or a date", ErrFile)
	}
	dir := filepath.Join(s.dir, imported, id)
	if at[id] == "" && readJSON(filepath.Join(dir, playedFile), &Row{}) == nil {
		at[id] = dir // another import brought it meanwhile
	}
	if at[id] != "" {
		n, err := addLessons(at[id], lessons)
		out.Known++
		out.Lessons += n
		return err
	}
	if _, err := os.Stat(dir); err == nil { // damaged: it can't be read, and is kept out of the way
		if err := os.Rename(dir, filepath.Join(s.dir, imported, fmt.Sprintf(".damaged-%s-%d", id, time.Now().UnixNano()))); err != nil {
			return err
		}
	}
	tmp := filepath.Join(s.dir, imported, "."+id) // whole or not at all; a name that starts so is never read
	if err := os.RemoveAll(tmp); err != nil {
		return err
	}
	if err := os.MkdirAll(tmp, 0o755); err != nil {
		return err
	}
	if rec != nil { // null: it could not be read on the device
		for ext, text := range map[string]string{"json": rec.JSON, "intents": rec.Intents, "events": rec.Events, "undone": rec.Undone} {
			if ext == "undone" && text == "" {
				continue
			}
			if err := os.WriteFile(filepath.Join(tmp, "1."+ext), []byte(text), 0o644); err != nil {
				return err
			}
		}
	}
	if _, err := addLessons(tmp, lessons); err != nil {
		return err
	}
	if err := write(filepath.Join(tmp, playedFile), g); err != nil {
		return err
	}
	if err := os.Rename(tmp, dir); err != nil {
		return err
	}
	at[id] = dir
	out.Added++
	return nil
}

// addLessons writes the lessons that say more than what dir has, and counts them.
func addLessons(dir string, lessons []map[string]json.RawMessage) (n int, err error) {
	for _, l := range lessons {
		var turn int
		if err := json.Unmarshal(l["turn"], &turn); err != nil || turn < 0 || turn > 9999 {
			return n, fmt.Errorf("%w: a turning point without a turn", ErrFile)
		}
		name := filepath.Join(dir, lessonFile(turn))
		var here, brought struct {
			State string `json:"state"`
			More  bool   `json:"more"`
		}
		b, err := json.Marshal(l)
		if err == nil {
			err = json.Unmarshal(b, &brought)
		}
		if err != nil {
			return n, fmt.Errorf("%w: %v", ErrFile, err)
		}
		if readJSON(name, &here) == nil && !(brought.State == protocol.LessonFound && here.State != protocol.LessonFound ||
			brought.State == here.State && here.More && !brought.More) {
			continue
		}
		if v := strings.TrimSpace(string(l["lines"])); v != "" && v != "null" {
			if err := write(filepath.Join(dir, linesFile(turn)), l["lines"]); err != nil {
				return n, err
			}
		}
		delete(l, "lines")
		if err := write(name, l); err != nil {
			return n, err
		}
		n++
	}
	return n, nil
}
