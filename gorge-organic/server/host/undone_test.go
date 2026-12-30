package host

import (
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/engine/view"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// Lines taken back, one inside another and one after the game went on, are read back whole and replay to the same events.
func TestUndoneLinesReplayExactly(t *testing.T) {
	t.Parallel()
	t.Run("gorge", func(t *testing.T) {
		undoneLines(t, diskOptions(t, t.TempDir()), TableConfig{Decks: []string{"a", "b"}}, 8, false)
	})
	t.Run("dirac", func(t *testing.T) { // Battlesphere's engine, with its payments and its bigger menus
		reg := testutil.CorpusRegistry(t)
		e, err := adapter.New([]string{"fdn"}, reg, dirac.SurfaceAutopay)
		if err != nil {
			t.Skip(err)
		}
		const decks = "../../dirac/testdata/bench/fdn"
		o := diskOptions(t, t.TempDir())
		o.Engines = map[string]game.Engine{e.Name(): e}
		o.Tokens = reg.Tokens
		o.LoadDeck = func(name string) (Deck, error) {
			_, cs, err := deck.Load(reg, filepath.Join(decks, name+".json"))
			return Deck{Name: name, Cards: cs}, err
		}
		undoneLines(t, o, TableConfig{Decks: testutil.DeckDirNames(t, decks)[:2], Engine: e.Name(), AutoMana: true}, 100, true)
	})
}

func undoneLines(t *testing.T, o Options, c TableConfig, answers int, wantCasts bool) {
	dir := o.Dir
	rewound := make(chan int, 1)
	o.OnRewind = func(_ TableID, _ int, n int, _ uint64) error { rewound <- n; return nil }
	r, err := New(o)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { r.Close() })
	c.ID, c.Seats, c.Seed, c.Humans, c.Spectator = "t1", 2, 42, []int{0}, view.Omniscient
	if err := r.AddTable(c); err != nil {
		t.Fatal(err)
	}
	if err := r.Start("t1"); err != nil {
		t.Fatal(err)
	}
	seq, casts := uint64(0), 0
	answer := func() { // a play where there is one: the first option that isn't a pass or giving up
		d := waitNextPending(t, r, "t1", 1, 0, seq)
		in := legalIntent(d)
		if len(d.PaymentActions) > 0 {
			a := d.PaymentActions[0]
			in.Choices, in.Payment, casts = nil, &decision.PaymentSelection{ActionID: a.ID, Plan: a.Plans[0]}, casts+1
		} else if d.Kind == decision.KPriority {
			for _, o := range d.Options {
				if !strings.HasPrefix(o.Label, "Pass") && o.Label != "Concede" {
					in.Choices = []int{o.Index}
					break
				}
			}
		}
		if err := r.SubmitIntent("t1", 1, 0, in); err != nil {
			t.Fatal(err)
		}
		seq = d.Seq
	}
	for range answers {
		answer()
	}
	for n := casts; wantCasts && casts == n; { // the first undos take back a cast
		answer()
	}
	m := liveMatch(t, r, "t1")
	var want []*events.Log
	undo := func() {
		waitNextPending(t, r, "t1", 1, 0, 0) // the person's turn to answer: nothing moves until they do
		m.mu.RLock()
		want = append(want, m.g.Log().Clone())
		m.mu.RUnlock()
		if err := r.Undo("t1", 1, 0); err != nil {
			t.Fatal(err)
		}
		waitRewind(t, rewound)
	}
	undo()
	undo()
	undo()
	seq = 0
	answer()
	answer()
	undo()

	got, err := ReadUndone(dir, "t1", 1)
	if err != nil || len(got) != len(want) {
		t.Fatalf("%d lines, %v; want %d", len(got), err, len(want))
	}
	m.mu.RLock()
	src := m.replaySource()
	m.mu.RUnlock()
	for i, l := range got {
		w := want[i]
		if len(l.Intents) != len(w.Intents) || l.At >= len(l.Intents) || l.Events != len(w.Events) {
			t.Fatalf("line %d: %d intents from %d, %d events; want %d and %d", i, len(l.Intents), l.At, l.Events, len(w.Intents), len(w.Events))
		}
		// From the file's intents alone: a fresh game, answered as the line was.
		g, err := src.engine.ReplayTo(w.Clone(), src.config, 0)
		if err != nil {
			t.Fatal(err)
		}
		for j, in := range l.Intents {
			if p, ok := g.(game.PaymentPlanner); ok && in.Payment != nil {
				p.EnsurePaymentActions() // as a saved game is resumed
			}
			if err := g.Submit(in); err != nil {
				t.Fatalf("line %d, intent %d: %v", i, j, err)
			}
		}
		if h := g.Log().Head(); h != l.Head || h != w.Head() {
			t.Fatalf("line %d replays to %s; the file says %s, the game had %s", i, h, l.Head, w.Head())
		}
	}
}

func TestUndoneFileIsCapped(t *testing.T) {
	dir := t.TempDir()
	if err := os.MkdirAll(filepath.Join(dir, "t1"), 0o755); err != nil {
		t.Fatal(err)
	}
	path := matchPath(dir, "t1", 1, ".undone")
	old := bytes.Repeat([]byte(`{"at":7}`+"\n"), undoneCap/9)
	if err := os.WriteFile(path, old, 0o644); err != nil {
		t.Fatal(err)
	}
	keepUndone(dir, "t1", 1, events.NewLog(1), 0)
	b, err := os.ReadFile(path)
	if err != nil || len(b) > undoneCap || !bytes.HasPrefix(b, []byte(`{"at":7}`+"\n")) || !bytes.HasPrefix(b[bytes.LastIndexByte(b[:len(b)-1], '\n')+1:], []byte(`{"at":0,`)) {
		t.Fatalf("%d bytes, %v", len(b), err)
	}
}

// A line can only be rebuilt with every undo after it, so one that could not be kept takes the older ones with it.
func TestUndoneFailureLeavesNoGap(t *testing.T) {
	dir := t.TempDir()
	path := matchPath(dir, "t1", 1, ".undone")
	if err := os.MkdirAll(path+".tmp", 0o755); err != nil { // in the way of the write
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(`{"at":4}`+"\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	keepUndone(dir, "t1", 1, events.NewLog(1), 0)
	if _, err := os.Stat(path); !os.IsNotExist(err) {
		t.Fatalf("the older undos are still there: %v", err)
	}
}
