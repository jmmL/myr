package adapter

import (
	"math/rand/v2"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// TestGenericChoiceLabels: a "this or that" choice (GenericChoice, the kernel's
// ChGenBranch) reaches the wire worded by its choices' text, as a charm's modes
// are, not as "Mode 1", "Mode 2" (Perforating Artist: sacrifice a nonland
// permanent, discard a card, or lose 3 life).
func TestGenericChoiceLabels(t *testing.T) {
	reg := testutil.CorpusRegistry(t)
	e, err := New([]string{"fdn"}, reg, dirac.SurfacePlay)
	if err != nil {
		t.Skip(err)
	}
	files, _ := filepath.Glob(filepath.Join("..", "testdata", "bench", "fdn", "*.json"))
	var with, rest [][]*cards.Card
	for _, f := range files {
		_, d, err := deck.Load(reg, f)
		if err != nil {
			t.Fatal(err)
		}
		has := false
		for _, c := range d {
			has = has || c.Faces[0].Name == "Perforating Artist"
		}
		if has {
			with = append(with, d)
		} else {
			rest = append(rest, d)
		}
	}
	asks, numbered := 0, map[string]int{}
	for i := 0; i < 400 && asks < 5; i++ {
		c := game.Config{Seed: uint64(7000 + i), Names: []string{"p0", "p1"}, Mulligans: 1,
			Decks: [][]*cards.Card{with[i%len(with)], rest[(i*7)%len(rest)]}}
		if e.Accepts(c) != nil {
			continue
		}
		gm, err := e.New(c)
		if err != nil {
			t.Fatal(err)
		}
		g := gm.(*Game)
		playOutRequired(t, g, c.Seed, func() {
			if g.d.Kind != dirac.DkChoose || g.d.Sub != dirac.ChGenBranch || g.kp.NStack == 0 {
				return
			}
			top := &g.kp.Stack[g.kp.NStack-1]
			if !hasGenericChoice(g.stackSA(top)) {
				return
			}
			src := g.tbl.Cards[top.Card].Name
			asks++
			var ls []string
			seen := map[string]bool{}
			for _, o := range g.Pending().Options {
				ls = append(ls, o.Label)
				if strings.HasPrefix(o.Label, "Mode ") || seen[o.Label] {
					numbered[src]++
				}
				seen[o.Label] = true
			}
			t.Logf("%s: %q", src, ls)
		})
	}
	if asks == 0 {
		t.Fatal("no GenericChoice ask in 400 games")
	}
	if len(numbered) > 0 {
		t.Errorf("of %d asks, numbered or repeated labels: %v", asks, numbered)
	}
}

func hasGenericChoice(sa *cards.SA) bool {
	for ; sa != nil; sa = sa.Sub {
		if sa.API == "GenericChoice" {
			return true
		}
	}
	return false
}

// playOutRequired is playOut whose random attacks include every attacker the
// ask marks Required (a creature that attacks each combat if able).
func playOutRequired(t *testing.T, g *Game, seed uint64, visit func()) {
	t.Helper()
	r := rand.New(rand.NewPCG(seed, 11))
	for i := 0; g.Pending() != nil; i++ {
		if i > 20000 {
			t.Fatal("no end in 20000 answers")
		}
		visit()
		d := g.Pending()
		in := randomIntent(d, r)
		if d.Kind == decision.KAttackers {
			for j, o := range d.Options {
				if o.Required && !slices.Contains(in.Choices, j) {
					in.Choices = append(in.Choices, j)
				}
			}
		}
		if err := g.Submit(in); err != nil {
			if err := g.Submit(fewestPicks(g, d)); err != nil {
				t.Fatalf("%s: %v", d.Kind, err)
			}
		}
	}
}
