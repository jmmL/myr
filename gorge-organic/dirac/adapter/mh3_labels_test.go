package adapter

import (
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/effects"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// labelDeck is a deck of the named cards, n of each, from reg.
func labelDeck(t *testing.T, reg *cards.Registry, names map[string]int) []*cards.Card {
	t.Helper()
	var d []*cards.Card
	for n, k := range names {
		c, ok := reg.Lookup(n)
		if !ok {
			t.Fatalf("no card %q in the corpus", n)
		}
		for i := 0; i < k; i++ {
			d = append(d, c)
		}
	}
	return d
}

// mh3LabelGames plays random games of deck a against deck b on the MH3 table
// (the arena's play surface), calling visit at every decision until it reports done.
func mh3LabelGames(t *testing.T, a, b map[string]int, visit func(g *Game) bool) {
	t.Helper()
	labelGames(t, "fdnblbmh3", a, b, visit)
}

func labelGames(t *testing.T, pool string, a, b map[string]int, visit func(g *Game) bool) {
	t.Helper()
	reg := testutil.CorpusRegistry(t)
	e, err := New([]string{pool}, reg, dirac.SurfacePlay)
	if err != nil {
		t.Skip(err)
	}
	da, db := labelDeck(t, reg, a), labelDeck(t, reg, b)
	for i := 0; i < 60; i++ {
		c := game.Config{Seed: uint64(9100 + i), Names: []string{"p0", "p1"}, Mulligans: 1, Decks: [][]*cards.Card{da, db}}
		if err := e.Accepts(c); err != nil {
			t.Fatal(err)
		}
		gm, err := e.New(c)
		if err != nil {
			t.Fatal(err)
		}
		g := gm.(*Game)
		done := false
		playOutRequired(t, g, c.Seed, func() {
			if !done {
				done = visit(g)
			}
		})
		if done {
			return
		}
	}
	t.Fatal("the position never came up in 60 random games")
}

// TestCharmModeLabelsFollowTheKernelMode: a charm's wire options are worded by
// the kernel option's own mode (its place in Choices$), not by the option's
// place among the offered modes. With no enchantment anywhere, Thraben Charm
// offers its first and third modes; the third was worded "Destroy target
// enchantment" and "exile any number of target players' graveyards" could not
// be found (arena, 21 Dec 2026).
func TestCharmModeLabelsFollowTheKernelMode(t *testing.T) {
	deck := map[string]int{"Thraben Charm": 12, "Aerie Auxiliary": 10, "Plains": 18}
	mh3LabelGames(t, deck, deck, func(g *Game) bool {
		d := g.Pending()
		if d.Kind != decision.KModes {
			return false
		}
		card, sa := g.modeSA()
		if sa == nil || sa.API != "Charm" || g.tbl.Cards[card].Name != "Thraben Charm" {
			return false
		}
		f := g.face(card)
		choices := strings.Split(sa.Params["Choices"], ",")
		gyAt := -1
		for i, o := range d.Options {
			m := int(g.acts[i].Mode())
			name := strings.TrimSpace(choices[m])
			want := strings.ReplaceAll(effects.CharmModeLabel(cards.ResolveSVar(f.SVars, name), name), "CARDNAME", f.Name)
			if o.Label != want {
				t.Fatalf("option %d (kernel mode %d): label %q, want %q", i, m, o.Label, want)
			}
			if strings.Contains(o.Label, "CARDNAME") {
				t.Fatalf("option %d: label %q still says CARDNAME", i, o.Label)
			}
			if m == 2 {
				gyAt = i
			}
		}
		// done once the graveyard mode was offered below its printed place
		return gyAt >= 0 && gyAt < 2 && strings.Contains(d.Options[gyAt].Label, "graveyards")
	})
}

// TestHandAbilityLabelsNameTheAbility: an activated ability's option reads
// "<card>: <its description>", as gorge's does. Perilous Landscape's cycling
// from hand read only "Perilous Landscape", beside its land play of the same
// name, so it looked as though it was never offered (arena, 21 Dec 2026).
func TestHandAbilityLabelsNameTheAbility(t *testing.T) {
	a := map[string]int{"Perilous Landscape": 12, "Island": 10, "Mountain": 9, "Plains": 9}
	b := map[string]int{"Plains": 40}
	mh3LabelGames(t, a, b, func(g *Game) bool {
		d := g.Pending()
		if d.Kind != decision.KPriority {
			return false
		}
		cycled := false
		for _, o := range d.Options {
			if o.Kind != "ability" {
				continue
			}
			if !strings.Contains(o.Label, ": ") {
				t.Fatalf("ability option %+v: label %q names no ability", o, o.Label)
			}
			if strings.HasPrefix(o.Label, "Perilous Landscape: Cycling") {
				cycled = true
			}
		}
		return cycled
	})
}

// TestModalLandAndAltCostLabels: a modal DFC's land back face is offered as
// "Play <back face>", and a cast through a card's own alternative cost carries
// "(alternative cost)", so neither reads as the card's plain cast. Boggart
// Trawler's land play was named "Boggart Trawler" and Flare of Malice's
// sacrifice cast "Flare of Malice" (arena, 21 Dec 2026).
func TestModalLandAndAltCostLabels(t *testing.T) {
	for _, tc := range []struct{ card, kind, want string }{
		{"Boggart Trawler", "play_land", "Play Boggart Bog"},
		{"Flare of Malice", "cast", "Flare of Malice (alternative cost)"},
	} {
		t.Run(tc.card, func(t *testing.T) {
			a := map[string]int{tc.card: 12, "Accursed Marauder": 16, "Swamp": 12}
			mh3LabelGames(t, a, map[string]int{"Plains": 40}, func(g *Game) bool {
				d := g.Pending()
				if d.Kind != decision.KPriority {
					return false
				}
				for _, o := range d.Options {
					if o.Kind != tc.kind || o.Obj == 0 || g.cardName(g.RefOf(o.Obj)) != tc.card {
						continue
					}
					if tc.kind == "cast" && o.AltCostIndex == 0 {
						continue
					}
					if o.Label != tc.want {
						t.Fatalf("label %q, want %q", o.Label, tc.want)
					}
					return true
				}
				return false
			})
		})
	}
}
