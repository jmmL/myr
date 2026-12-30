package aline

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/engine/view"
	"github.com/adams-shaun/gorge/organic"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// TestHumanLog replays an arena recording (ALINE_REC, decks from ALINE_DECKS) and prints a readable game log: each
// turn's life, boards and hands, and every choice with more than one option (what was chosen, what else was offered).
func TestHumanLog(t *testing.T) {
	root, rec, deckDir := os.Getenv("ALINE_ROOT"), os.Getenv("ALINE_REC"), os.Getenv("ALINE_DECKS")
	if root == "" || rec == "" || deckDir == "" {
		t.Skip("ALINE_ROOT / ALINE_REC / ALINE_DECKS not set")
	}
	var meta struct {
		Seed      uint64   `json:"seed"`
		Names     []string `json:"names"`
		Decks     []string `json:"decks"`
		Mulligans int      `json:"mulligans"`
	}
	b, _ := os.ReadFile(rec + ".json")
	json.Unmarshal(b, &meta)
	var ins []decision.Intent
	f, _ := os.Open(rec + ".intents")
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	for sc.Scan() {
		var in decision.Intent
		json.Unmarshal(sc.Bytes(), &in)
		ins = append(ins, in)
	}
	ar, err := organic.NewArena(organic.ArenaConfig{Deck: filepath.Join(root, "draft-zero/data/gorge/decks/FDN_top_00004_RG.json"),
		Belief: 28366, BeliefPool: filepath.Join(root, "draft-zero/data/gorge/pool.tsv"),
		CardsDir: filepath.Join(root, "gorge-organic/.cards")}, nil)
	if err != nil {
		t.Fatal(err)
	}
	adapter.ExtraDecks = ar.Belief()
	defer func() { adapter.ExtraDecks = nil }()
	reg := testutil.CorpusRegistry(t)
	e, _ := adapter.New([]string{"fdn"}, reg, dirac.SurfaceAutopay)
	var decks [][]*cards.Card
	for _, id := range meta.Decks {
		_, d, err := deck.Load(reg, filepath.Join(deckDir, id+".json"))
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
	who := []string{"YOU", "BOT"}
	names := func(cs []view.CardView, field bool) string {
		var out []string
		for _, c := range cs {
			s := c.Name
			if field && strings.Contains(c.Types, "Creature") {
				s += fmt.Sprintf(" %d/%d", c.Power, c.Toughness)
			}
			if field && c.Tapped {
				s += "(T)"
			}
			out = append(out, s)
		}
		return strings.Join(out, ", ")
	}
	lastTurn := -1
	for i, in := range ins {
		d := g.Pending()
		if d == nil {
			t.Fatalf("intent %d: no decision", i)
		}
		v0 := view.Project(g.Board(), g.Chars(), 0, d)
		if int(v0.Turn) != lastTurn {
			lastTurn = int(v0.Turn)
			v1 := view.Project(g.Board(), g.Chars(), 1, d)
			fmt.Printf("\n=== turn %d (active %s) life YOU %d BOT %d\n", v0.Turn, who[v0.Active], v0.Players[0].Life, v0.Players[1].Life)
			fmt.Printf("  YOU field: %s\n  YOU hand:  %s\n", names(v0.Players[0].Battlefield, true), names(v0.Players[0].Hand, false))
			fmt.Printf("  BOT field: %s\n  BOT hand:  %s\n", names(v1.Players[1].Battlefield, true), names(v1.Players[1].Hand, false))
		}
		if len(d.Options) > 1 && in.Choices != nil {
			var pick, rest []string
			chosen := map[int]bool{}
			for _, c := range in.Choices {
				chosen[c] = true
				if c >= 0 && c < len(d.Options) {
					pick = append(pick, d.Options[c].Label)
				}
			}
			for k, o := range d.Options {
				if !chosen[k] {
					rest = append(rest, o.Label)
				}
			}
			if len(rest) > 8 {
				rest = append(rest[:8], fmt.Sprintf("+%d more", len(rest)-8))
			}
			fmt.Printf("  [%s %s %v] %q -> %s   | other: %s\n", who[d.Player], d.Kind, v0.Step, d.Prompt,
				strings.Join(pick, " + "), strings.Join(rest, "; "))
		}
		if in.Payment != nil {
			label := "?"
			for _, pa := range d.PaymentActions {
				if pa.ID == in.Payment.ActionID {
					label = pa.Label
				}
			}
			fmt.Printf("  [%s CAST %v] %s\n", who[d.Player], v0.Step, label)
		}
		if err := g.Submit(in); err != nil {
			t.Fatalf("intent %d: %v", i, err)
		}
	}
	v := view.Project(g.Board(), g.Chars(), 0, nil)
	fmt.Printf("\n=== end: life YOU %d BOT %d\n", v.Players[0].Life, v.Players[1].Life)
}
