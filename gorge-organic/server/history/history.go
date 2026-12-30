// Package history is a server's list of a person's finished games, in the folder the host records its games in.
//
// A game a person began from the page has played.json beside its record (Began), which names the player: the records alone
// don't say whether a person or a script played. What the record holds, the list reads from it (facts.go). A game that came
// from another device (Import) lies in the same shape under imported/. Beside a game lie the turning points found in it:
// lesson-N.json in words and numbers, lines-N.json with the boards, N the turn asked for (0: the whole game).
//
// The web version keeps the same rows in the browser (play/webapp/js/history.js) and exports them as the file Import reads.
package history

import (
	"cmp"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"log"
	"maps"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"sync"
	"time"
)

// Format numbers the rows and the exported file.
const Format = 1

const (
	playedFile = "played.json"
	imported   = "imported"
)

// Made is what played a game, by names that outlast it: a bot's policy name has stood for several networks.
type Made struct {
	Engine  string `json:"engine,omitempty"`  // the engine's commit
	Net     string `json:"net,omitempty"`     // the start of the network file's sha256
	BotName string `json:"botName,omitempty"` // the bot's name on the page
	Set     string `json:"set"`               // the card set, as the page names it
}

// Row is a game or a lesson as the page reads it: the web version's row, field for field.
type Row map[string]any

// Store is the history in one folder. Its methods can be called at once from several requests.
type Store struct {
	dir string

	mu    sync.Mutex
	known map[string]read // by folder
}

// read is what a folder said, and the state of its files then.
type read struct {
	at  string
	row Row
}

// Open is the history of the games recorded in dir.
func Open(dir string) *Store { return &Store{dir: dir, known: map[string]read{}} }

// Began notes that by ("person", or "test" for a driven browser) began the game of a new table.
func (s *Store) Began(table, by string, m Made) error {
	var id [8]byte
	if _, err := rand.Read(id[:]); err != nil {
		return err
	}
	dir := filepath.Join(s.dir, table)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	return write(filepath.Join(dir, playedFile), struct {
		Format  int    `json:"format"`
		ID      string `json:"id"`
		Started string `json:"started"`
		By      string `json:"by"`
		Made
	}{Format, hex.EncodeToString(id[:]), stamp(time.Now()), by, m})
}

// stamp is a time as JavaScript's toISOString writes it, so that the rows of both versions sort together.
func stamp(t time.Time) string { return t.UTC().Format("2006-01-02T15:04:05.000Z") }

// Games are the finished games, oldest first. One that can't be read is left out, and logged.
func (s *Store) Games() ([]Row, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	games, err := s.games()
	rows := slices.Collect(maps.Values(games))
	slices.SortFunc(rows, func(a, b Row) int {
		return cmp.Or(cmp.Compare(a.text("ended"), b.text("ended")), cmp.Compare(a.text("id"), b.text("id")))
	})
	return rows, err
}

func (r Row) text(key string) string { v, _ := r[key].(string); return v }

// folders are the games' folders, finished or not.
func (s *Store) folders() ([]string, error) {
	var out []string
	for _, in := range []string{s.dir, filepath.Join(s.dir, imported)} {
		es, err := os.ReadDir(in)
		if err != nil && !errors.Is(err, fs.ErrNotExist) {
			return nil, err
		}
		for _, e := range es {
			dir := filepath.Join(in, e.Name())
			if _, err := os.Stat(filepath.Join(dir, playedFile)); err == nil && e.Name()[0] != '.' {
				out = append(out, dir)
			}
		}
	}
	return out, nil
}

// games are the finished games by folder.
func (s *Store) games() (map[string]Row, error) {
	dirs, err := s.folders()
	if err != nil {
		return nil, err
	}
	out := map[string]Row{}
	for _, dir := range dirs {
		at := state(dir)
		k, ok := s.known[dir]
		if !ok || k.at != at {
			row, err := game(dir)
			if err != nil {
				log.Printf("history: %s: %v", dir, err)
			}
			k = read{at, row}
			s.known[dir] = k
		}
		if k.row != nil {
			out[dir] = k.row
		}
	}
	return out, nil
}

// state changes when a game's files do.
func state(dir string) string {
	out := ""
	for _, name := range []string{playedFile, "1.json", "1.events"} {
		if st, err := os.Stat(filepath.Join(dir, name)); err == nil {
			out += fmt.Sprint(st.Size(), " ", st.ModTime().UnixNano(), " ")
		}
	}
	return out
}

// game reads the row of a folder; nil is a game that isn't finished.
func game(dir string) (Row, error) {
	var row Row
	if err := readJSON(filepath.Join(dir, playedFile), &row); err != nil {
		return nil, err
	}
	if row.text("id") == "" {
		return nil, errors.New("played.json names no id")
	}
	if row.text("result") != "" { // from another device, with its facts
		return row, nil
	}
	f, err := readFacts(dir)
	if err != nil || f == nil {
		return nil, err
	}
	b, err := json.Marshal(f)
	if err != nil {
		return nil, err
	}
	if row.text("ended") == "" {
		st, err := os.Stat(filepath.Join(dir, "1.events"))
		if err != nil {
			return nil, err
		}
		row["ended"] = stamp(st.ModTime())
	}
	return row, json.Unmarshal(b, &row)
}

var lessonName = regexp.MustCompile(`^lesson-(\d{1,4})\.json$`)

// Lessons are the turning points found in the finished games, without their boards.
func (s *Store) Lessons() ([]Row, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	games, err := s.games()
	if err != nil {
		return nil, err
	}
	out := []Row{}
	for _, dir := range slices.Sorted(maps.Keys(games)) {
		es, err := os.ReadDir(dir)
		if err != nil {
			return nil, err
		}
		for _, e := range es {
			m := lessonName.FindStringSubmatch(e.Name())
			if m == nil {
				continue
			}
			var row Row
			if err := readJSON(filepath.Join(dir, e.Name()), &row); err != nil {
				log.Printf("history: %s: %v", dir, err)
				continue
			}
			row["game"] = games[dir]["id"]
			row["turn"], _ = strconv.Atoi(m[1])
			out = append(out, row)
		}
	}
	return out, nil
}

// Lines are a lesson's own, with the board at each step; nil when there are none.
func (s *Store) Lines(id string, turn int) (json.RawMessage, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	games, err := s.games()
	if err != nil {
		return nil, err
	}
	for dir, row := range games {
		if row.text("id") == id {
			b, err := os.ReadFile(filepath.Join(dir, linesFile(turn)))
			if errors.Is(err, fs.ErrNotExist) {
				return nil, nil
			}
			return b, err
		}
	}
	return nil, nil
}

func lessonFile(turn int) string { return fmt.Sprintf("lesson-%d.json", turn) }
func linesFile(turn int) string  { return fmt.Sprintf("lines-%d.json", turn) }

func readJSON(name string, into any) error {
	b, err := os.ReadFile(name)
	if err != nil {
		return err
	}
	return json.Unmarshal(b, into)
}

// write puts v into a file whole or not at all.
func write(name string, v any) error {
	b, err := json.Marshal(v)
	if err != nil {
		return err
	}
	tmp := name + ".tmp"
	f, err := os.Create(tmp)
	if err != nil {
		return err
	}
	_, err = f.Write(b)
	if err := errors.Join(err, f.Sync(), f.Close()); err != nil {
		return err
	}
	return os.Rename(tmp, name)
}
