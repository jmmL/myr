package history

import (
	"errors"
	"io/fs"
	"log"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/adams-shaun/gorge/server/host"
	"github.com/adams-shaun/gorge/server/protocol"
)

// every is how often a better line that is still being played out is written.
const every = 5 * time.Second

// Keep is f, with what its searches say kept in the history.
func (s *Store) Keep(f host.LessonFinder) host.LessonFinder {
	return &keeper{LessonFinder: f, s: s, heard: map[string]*heard{}}
}

type keeper struct {
	host.LessonFinder
	s *Store

	mu    sync.Mutex
	heard map[string]*heard // by the search's key
}

// heard is a search's latest answer.
type heard struct {
	l       protocol.Lesson // without its boards once it is written and final
	steps   int
	written bool
	at      time.Time // when an answer was last written
}

func steps(l protocol.Lesson) int {
	if l.Lesson == nil {
		return 0
	}
	return len(l.Lesson.Best)
}

func (k *keeper) Lesson(key string, g host.FinishedGame) protocol.Lesson {
	l := k.LessonFinder.Lesson(key, g)
	if l.State != protocol.LessonFound && l.State != protocol.LessonNone {
		return l
	}
	k.mu.Lock()
	defer k.mu.Unlock()
	h := k.heard[key]
	if h == nil {
		h = &heard{}
		k.heard[key] = h
	}
	if h.l.State == l.State && h.l.More == l.More && h.steps == steps(l) && (h.written || l.More) {
		return l
	}
	first := h.l.State != l.State
	h.l, h.steps, h.written = l, steps(l), false
	if first || !l.More || time.Since(h.at) > every {
		k.write(key, h)
	}
	return l
}

func (k *keeper) Leave(key string) {
	k.LessonFinder.Leave(key)
	k.mu.Lock()
	defer k.mu.Unlock()
	if h := k.heard[key]; h != nil {
		k.write(key, h)
		delete(k.heard, key) // the next search in it is a new one
	}
}

func (k *keeper) write(key string, h *heard) {
	if h.written {
		return
	}
	h.written, h.at = true, time.Now()
	if err := k.s.keepLesson(key, h.l); err != nil {
		log.Printf("history: lesson %s: %v", key, err)
		h.written = false
	} else if !h.l.More {
		h.l.Lesson = nil
	}
}

// said is a play in words.
type said struct {
	Seat int      `json:"seat"`
	Say  []string `json:"say"`
}

// lessonRow is the web version's row of a lesson (history.js, gist).
type lessonRow struct {
	Format  int      `json:"format"`
	Game    string   `json:"game"`
	Turn    int      `json:"turn"`
	At      string   `json:"at"`
	State   string   `json:"state"`
	More    bool     `json:"more"`
	OnTurn  int      `json:"onTurn,omitempty"`
	OwnWin  *float64 `json:"ownWin,omitempty"`
	BestWin *float64 `json:"bestWin,omitempty"`
	Own     []said   `json:"own,omitempty"`
	Best    []said   `json:"best,omitempty"`
	Engine  string   `json:"engine,omitempty"`
	Net     string   `json:"net,omitempty"`
	BotName string   `json:"botName,omitempty"`
}

// keepLesson writes what the search key ("g12/1", or "g12/1/5" for turn 5) says, if a person began that game. A search
// that found nothing does not undo what an earlier one found.
func (s *Store) keepLesson(key string, l protocol.Lesson) error {
	at := strings.Split(key, "/")
	if len(at) < 2 || at[1] != "1" {
		return nil
	}
	turn := 0
	if len(at) > 2 {
		var err error
		if turn, err = strconv.Atoi(at[2]); err != nil {
			return err
		}
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	dir := filepath.Join(s.dir, at[0])
	var game Row
	if err := readJSON(filepath.Join(dir, playedFile), &game); errors.Is(err, fs.ErrNotExist) {
		return nil
	} else if err != nil {
		return err
	}
	name := filepath.Join(dir, lessonFile(turn))
	var old Row
	if readJSON(name, &old) == nil && old.text("state") == protocol.LessonFound && l.Lesson == nil {
		return nil
	}
	row := lessonRow{Format: Format, Game: game.text("id"), Turn: turn, At: stamp(time.Now()), State: l.State, More: l.More,
		Engine: game.text("engine"), Net: game.text("net"), BotName: game.text("botName")}
	if x := l.Lesson; x != nil {
		row.OnTurn, row.OwnWin, row.BestWin, row.Own, row.Best = x.Turn, &x.OwnWin, &x.BestWin, words(x.Own), words(x.Best)
		if err := write(filepath.Join(dir, linesFile(turn)), x); err != nil {
			return err
		}
	}
	return write(name, row)
}

func words(steps []protocol.LessonStep) []said {
	out := []said{}
	for _, s := range steps {
		if len(s.Say) > 0 {
			out = append(out, said{int(s.Seat), s.Say})
		}
	}
	return out
}
