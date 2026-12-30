package host

import (
	"bytes"
	"encoding/json"
	"errors"
	"io/fs"
	"log"
	"os"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/events"
)

// undoneCap is the most bytes <k>.undone holds. The oldest undos go first.
const undoneCap = 256 << 10

// undo is a line of <k>.undone: what one undo took off the match's intents.
type undo struct {
	At      int               `json:"at"`      // intents left
	Events  int               `json:"events"`  // events before the undo
	Head    string            `json:"head"`    // the event log's hash before the undo: a replay of the line ends on it
	Intents []decision.Intent `json:"intents"` // intents taken off
}

// keepUndone adds what an undo is about to take off to <k>.undone. l is the log before it, and at the intents that
// stay. The game doesn't need the file, so a failure is only logged.
func keepUndone(dir string, t TableID, k int, l *events.Log, at int) {
	path := matchPath(dir, t, k, ".undone")
	b, err := json.Marshal(undo{At: at, Events: len(l.Events), Head: l.Head(), Intents: l.Intents[at:]})
	if err == nil {
		var old []byte
		if old, err = os.ReadFile(path); err == nil || errors.Is(err, fs.ErrNotExist) {
			b = append(append(old, b...), '\n')
			for len(b) > undoneCap {
				b = b[bytes.IndexByte(b, '\n')+1:]
			}
			err = writeFileAtomic(path, b, false)
		}
	}
	if err != nil {
		os.Remove(path) // the older lines can't be rebuilt across the gap
		log.Printf("host: match %s/%d: undone moves not kept: %v", t, k, err)
	}
}

// Undone is a match as it stood just before an undo.
type Undone struct {
	At      int // the intent the undo went back to: up to there the line is what the match went on from
	Events  int
	Head    string // events.Log.Head after the last intent
	Intents []decision.Intent
}

// ReadUndone gives the lines a match's undos took back, oldest first, each whole from the match's first intent. The
// match's record has the seed, decks and settings to replay them with, on the engine that played it.
func ReadUndone(dir string, t TableID, k int) ([]Undone, error) {
	var undos []undo
	if err := readLines(matchPath(dir, t, k, ".undone"), func(b []byte) error {
		var u undo
		err := json.Unmarshal(b, &u)
		undos = append(undos, u)
		return err
	}); err != nil {
		if errors.Is(err, fs.ErrNotExist) {
			return nil, nil
		}
		return nil, err
	}
	var line []decision.Intent
	if err := readLines(matchPath(dir, t, k, ".intents"), func(b []byte) error {
		var in decision.Intent
		err := json.Unmarshal(b, &in)
		line = append(line, in)
		return err
	}); err != nil {
		return nil, err
	}
	// Backwards from the match's end: what an undo left is the start of whatever came next.
	out := make([]Undone, len(undos))
	for i := len(undos) - 1; i >= 0; i-- {
		u := undos[i]
		if u.At > len(line) {
			return out[i+1:], nil // the match's own files were cut short: older lines have lost their start
		}
		line = append(line[:u.At:u.At], u.Intents...)
		out[i] = Undone{At: u.At, Events: u.Events, Head: u.Head, Intents: line}
	}
	return out, nil
}
