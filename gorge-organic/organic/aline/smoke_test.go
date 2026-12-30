package aline

import (
	"context"
	"os"
	"path/filepath"
	"strconv"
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

// TestSmokeSelfPlay plays one served game with the a-line seat in both chairs. It needs the model process:
//
//	ALINE_ROOT=/path/to/mtg-rl ALINE_SIMS=0 go test ./organic/aline -run Smoke -v
//
// ALINE_PLAYOUT=N (with ALINE_SIMS > 0) plays both chairs by play-out search, N play-outs per candidate, the model
// answered in Go from ALINE_GONET (default organic/runs/069-speed/a3.orgw).
func TestSmokeSelfPlay(t *testing.T) {
	root := os.Getenv("ALINE_ROOT")
	if root == "" {
		t.Skip("ALINE_ROOT not set")
	}
	sims, _ := strconv.Atoi(os.Getenv("ALINE_SIMS"))
	playout, _ := strconv.Atoi(os.Getenv("ALINE_PLAYOUT"))
	gonet := ""
	if playout > 0 {
		gonet = os.Getenv("ALINE_GONET")
		if gonet == "" {
			gonet = filepath.Join(root, "organic/runs/069-speed/a3.orgw")
		}
	}
	belief, _ := strconv.Atoi(os.Getenv("ALINE_BELIEF"))
	if belief == 0 {
		belief = 28366
	}
	pm, err := organic.StartPipeModel(root, filepath.Join(root, "draft-zero/.venv/bin/python"), "organic/arena_model.py",
		"--ckpt", "organic/runs/055-wide/final.pt")
	if err != nil {
		t.Fatal(err)
	}
	defer pm.Close()
	t0 := time.Now()
	ar, err := organic.NewArena(organic.ArenaConfig{Deck: filepath.Join(root, "draft-zero/data/gorge/decks/FDN_top_00004_RG.json"),
		Belief: belief, BeliefPool: filepath.Join(root, "draft-zero/data/gorge/pool.tsv"),
		CardsDir: filepath.Join(root, "gorge-organic/.cards"), Playout: playout, GoNet: gonet, GoThreads: 4}, pm)
	if err != nil {
		t.Fatal(err)
	}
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
	t0 = time.Now()
	gm, err := e.New(game.Config{Seed: 11, Names: []string{"p0", "p1"}, Decks: decks, Mulligans: 2})
	if err != nil {
		t.Fatal(err)
	}
	t.Logf("game built in %v", time.Since(t0))
	g := gm.(*adapter.Game)
	seats := []*Seat{{name: "a0", arena: ar, sims: sims, seed: 1}, {name: "a1", arena: ar, sims: sims, seed: 2}}
	t0 = time.Now()
	n := 0
	var slow time.Duration
	for g.Pending() != nil && n < 3000 {
		d := g.Pending().Clone()
		s := seats[d.Player]
		t1 := time.Now()
		in, err := s.DecideGame(context.Background(), g.Fork(), *d)
		if dt := time.Since(t1); dt > slow {
			slow = dt
		}
		if err != nil {
			t.Fatalf("decision %d: %v", n, err)
		}
		if err := g.Submit(in); err != nil {
			t.Fatalf("decision %d (%s): submit: %v", n, d.Kind, err)
		}
		n++
	}
	b := g.Board()
	t.Logf("%d decisions in %v (slowest %v); over %v; life %d/%d; fallbacks %d/%d; searched %v; stats %+v",
		n, time.Since(t0), slow, b.Over, b.Players[0].Life, b.Players[1].Life, seats[0].bad, seats[1].bad,
		seats[0].g.Searched, seats[0].g.Stats())
	if seats[0].bad+seats[1].bad > 0 {
		t.Errorf("fallbacks: %d", seats[0].bad+seats[1].bad)
	}
}
