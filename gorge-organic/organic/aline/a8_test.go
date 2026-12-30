package aline

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/organic"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// goOnly is the arena's Evaluator for a seat whose model is answered in Go: a row that reaches it is a bug.
type goOnly struct{ calls atomic.Int64 }

func (g *goOnly) Eval(organic.Row, []float32) (float32, error) {
	g.calls.Add(1)
	return 0, errors.New("aline test: a row reached the Python model although the seat answers in Go")
}

// a8Arena builds the a8 crown's arena (exp 245; CROWNED_BOT.md): a7's network in Go, exp 200's opening rules, play-out
// search cap 64 with the stop rule, 202's look-ahead imagined games at tau 0.03 (k 1), 142's cache 4 MiB.
func a8Arena(t *testing.T, root string, belief int, ev organic.Evaluator) *organic.Arena {
	t.Helper()
	cardsDir := os.Getenv("ALINE_CARDS") // the tables this test binary was built for (default: the root's engine tree)
	if cardsDir == "" {
		cardsDir = filepath.Join(root, "gorge-organic/.cards")
	}
	ar, err := organic.NewArena(organic.ArenaConfig{Deck: filepath.Join(root, "draft-zero/data/gorge/decks/FDN_top_00004_RG.json"),
		Belief: belief, BeliefPool: filepath.Join(root, "draft-zero/data/gorge/pool.tsv"),
		CardsDir: cardsDir, Playout: 64, PlayoutTau: 0.0067,
		GoNet: filepath.Join(root, "organic/runs/170-retrain-corrected/pick/final.orgw"), GoThreads: 4,
		StopZ: 2, StopEq: 0.005, StopStep: 8,
		OpenRule:   filepath.Join(root, "organic/runs/200-mulligan/open_fit/open_rule.json"),
		BottomRule: filepath.Join(root, "organic/runs/200-mulligan/bottom_fit/bottom_rule.json"),
		LookTau:    0.03, LookK: 1, CacheMB: 4}, ev)
	if err != nil {
		t.Fatal(err)
	}
	return ar
}

// TestSmokeA8 (exp 245) plays one served game with the a8 crown's arena seat in both chairs: every decision is
// answered in Go (no row reaches the Python model), the opening rules decide the mulligans, the look-ahead player
// runs inside the searches, and no seat falls back. Needs the runtime tree:
//
//	ALINE_ROOT=/path/to/mtg-rl [ALINE_CARDS=<tree>/.cards] go test ./organic/aline -run SmokeA8 -v
func TestSmokeA8(t *testing.T) {
	root := os.Getenv("ALINE_ROOT")
	if root == "" {
		t.Skip("ALINE_ROOT not set")
	}
	ev := &goOnly{}
	t0 := time.Now()
	ar := a8Arena(t, root, 28366, ev)
	t.Logf("arena ready in %v (%d closed-list decks)", time.Since(t0), len(ar.Belief()))
	adapter.ExtraDecks = ar.Belief()
	defer func() { adapter.ExtraDecks = nil }()
	reg := testutil.CorpusRegistry(t)
	e, err := adapter.New([]string{"fdn"}, reg, dirac.SurfaceAutopay)
	if err != nil {
		t.Fatal(err)
	}
	var decks [][]*cards.Card
	for _, f := range []string{"000_FDN_top_00001_WB.json", "001_FDN_top_00032_WU.json"} {
		_, d, err := deck.Load(reg, filepath.Join("..", "..", "dirac", "testdata", "bench", "fdn", f))
		if err != nil {
			t.Fatal(err)
		}
		decks = append(decks, d)
	}
	gm, err := e.New(game.Config{Seed: 245, Names: []string{"p0", "p1"}, Decks: decks, Mulligans: 2})
	if err != nil {
		t.Fatal(err)
	}
	g := gm.(*adapter.Game)
	seats := []*Seat{{name: "a0", arena: ar, sims: 1, seed: 1}, {name: "a1", arena: ar, sims: 1, seed: 2}}
	n := 0
	var slow time.Duration
	t0 = time.Now()
	for g.Pending() != nil && n < 3000 {
		d := g.Pending().Clone()
		s := seats[d.Player]
		t1 := time.Now()
		in, err := s.DecideGame(context.Background(), g.Fork(), *d)
		slow = max(slow, time.Since(t1))
		if err != nil {
			t.Fatalf("decision %d: %v", n, err)
		}
		if err := g.Submit(in); err != nil {
			t.Fatalf("decision %d (%s): submit: %v", n, d.Kind, err)
		}
		n++
	}
	var st organic.Stats
	for _, s := range seats {
		x := s.g.Stats()
		st.OpenDec += x.OpenDec
		st.LookDec += x.LookDec
		st.PoDecisions += x.PoDecisions
		st.Pc142Calls[0] += x.Pc142Calls[0]
		st.Pc142Calls[1] += x.Pc142Calls[1]
		st.GoEvals += x.GoEvals
	}
	b := g.Board()
	t.Logf("%d decisions in %v (slowest %v); over %v; life %d/%d; fallbacks %d/%d; searched %v; open %d look %d searched moves %d go evals %d cache calls %v",
		n, time.Since(t0), slow, b.Over, b.Players[0].Life, b.Players[1].Life, seats[0].bad, seats[1].bad,
		seats[0].g.Searched, st.OpenDec, st.LookDec, st.PoDecisions, st.GoEvals, st.Pc142Calls)
	if ev.calls.Load() != 0 {
		t.Errorf("%d rows reached the Python model", ev.calls.Load())
	}
	if seats[0].bad+seats[1].bad > 0 {
		t.Errorf("fallbacks: %d", seats[0].bad+seats[1].bad)
	}
	if !seats[0].g.Searched || st.PoDecisions == 0 || st.LookDec == 0 || st.OpenDec == 0 {
		t.Errorf("a8 not playing as crowned: searched %v, searched moves %d, look decisions %d, opening decisions %d",
			seats[0].g.Searched, st.PoDecisions, st.LookDec, st.OpenDec)
	}
}

// TestArenaRuleNeedsGoNet (exp 245): the opening rules read the network's vectors in Go, so they need GoNet.
func TestArenaRuleNeedsGoNet(t *testing.T) {
	root := os.Getenv("ALINE_ROOT")
	if root == "" {
		t.Skip("ALINE_ROOT not set")
	}
	_, err := organic.NewArena(organic.ArenaConfig{Deck: filepath.Join(root, "draft-zero/data/gorge/decks/FDN_top_00004_RG.json"),
		CardsDir: filepath.Join(root, "gorge-organic/.cards"), OpenRule: "x.json"}, &goOnly{})
	if err == nil || !strings.Contains(err.Error(), "GoNet") {
		t.Fatalf("an opening rule without GoNet: %v", err)
	}
}
