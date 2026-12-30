package aline

import (
	"bufio"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/organic"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// TestReplayRecorded replays an arena recording (ALINE_REC=dir/1) and asks the seat at each bot decision.
func TestReplayRecorded(t *testing.T) {
	root, rec := os.Getenv("ALINE_ROOT"), os.Getenv("ALINE_REC")
	if root == "" || rec == "" {
		t.Skip("ALINE_ROOT / ALINE_REC not set")
	}
	var meta struct {
		Seed      uint64   `json:"seed"`
		Names     []string `json:"names"`
		Decks     []string `json:"decks"`
		Mulligans int      `json:"mulligans"`
	}
	b, _ := os.ReadFile(rec + ".json")
	if err := json.Unmarshal(b, &meta); err != nil {
		t.Fatal(err)
	}
	var ins []decision.Intent
	f, _ := os.Open(rec + ".intents")
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		var in decision.Intent
		json.Unmarshal(sc.Bytes(), &in)
		ins = append(ins, in)
	}
	pm, err := organic.StartPipeModel(root, filepath.Join(root, "draft-zero/.venv/bin/python"), "organic/arena_model.py",
		"--ckpt", "organic/runs/055-wide/final.pt")
	if err != nil {
		t.Fatal(err)
	}
	defer pm.Close()
	ar, err := organic.NewArena(organic.ArenaConfig{Deck: filepath.Join(root, "draft-zero/data/gorge/decks/FDN_top_00004_RG.json"),
		Belief: 28366, BeliefPool: filepath.Join(root, "draft-zero/data/gorge/pool.tsv"),
		CardsDir: filepath.Join(root, "gorge-organic/.cards")}, pm)
	if err != nil {
		t.Fatal(err)
	}
	adapter.ExtraDecks = ar.Belief()
	defer func() { adapter.ExtraDecks = nil }()
	reg := testutil.CorpusRegistry(t)
	e, _ := adapter.New([]string{"fdn"}, reg, dirac.SurfaceAutopay)
	var decks [][]*cards.Card
	for _, id := range meta.Decks {
		_, d, err := deck.Load(reg, filepath.Join("..", "..", "dirac", "testdata", "bench", "fdn", id+".json"))
		if err != nil {
			t.Fatal(err)
		}
		decks = append(decks, d)
	}
	gm, err := e.New(game.Config{Seed: meta.Seed, Names: meta.Names, Decks: decks, Mulligans: meta.Mulligans})
	if err != nil {
		t.Fatal(err)
	}
	g := gm.(*adapter.Game)
	s := &Seat{name: "a3", arena: ar, seed: 1}
	for i, in := range ins {
		d := g.Pending()
		if d == nil {
			t.Fatalf("intent %d: no decision", i)
		}
		if d.Player == 1 {
			got, err := s.DecideGame(context.Background(), g.Fork(), *d.Clone())
			labels := []string{}
			for _, o := range d.Options {
				labels = append(labels, o.Kind+":"+o.Label)
			}
			t.Logf("intent %d %s opts %v paid %d -> seat %v (err %v) recorded %v", i, d.Kind, labels, len(d.PaymentActions), got.Choices, err, in.Choices)
		}
		if err := g.Submit(in); err != nil {
			t.Fatalf("intent %d: %v", i, err)
		}
	}
}
