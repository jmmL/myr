package adapter

import (
	"fmt"
	"math/rand/v2"
	"os"
	"reflect"
	"sort"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// unpaidGames plays games of a deck against itself in which both seats mostly play lands and pass, and calls visit at each priority with
// the ways its player can't pay for.
func unpaidGames(t *testing.T, names map[string]int, games int, visit func(g *Game, d *decision.Decision, un []decision.PotentialAction)) {
	t.Helper()
	failed := func(e any) { t.Errorf("the look at the menu failed: %v", e) }
	dirac.DebugKeepMenu = failed
	defer func() { dirac.DebugKeepMenu = nil }()
	reg := testutil.CorpusRegistry(t)
	e, err := New([]string{"fdnblbmh3"}, reg, dirac.SurfacePlay)
	if err != nil {
		t.Skip(err)
	}
	deck := labelDeck(t, reg, names)
	for i := range games {
		seed := uint64(500 + i)
		gm, err := e.New(game.Config{Seed: seed, Names: []string{"p0", "p1"}, Mulligans: 1, Decks: [][]*cards.Card{deck, deck}, KeepBest: 3, HandTap: 3})
		if err != nil {
			t.Fatal(err)
		}
		g, r := gm.(*Game), rand.New(rand.NewPCG(seed, 5))
		for n := 0; n < 700 && g.Pending() != nil; n++ {
			d := g.Pending()
			if d.Kind == decision.KPriority {
				before := position(g)
				var un []decision.PotentialAction
				for _, a := range g.Chars().PotentialActions(state.PlayerID(d.Player)) {
					if a.Payable != nil {
						un = append(un, a)
					}
				}
				if !reflect.DeepEqual(position(g), before) {
					t.Fatal("looking changed the game")
				}
				visit(g, d, un)
				play := ofKind(d, "play_land")
				if len(play) > 0 {
					pick(t, g, play[0].Index)
					continue
				}
				if r.IntN(6) > 0 {
					if pass := ofKind(d, "pass"); len(pass) > 0 {
						pick(t, g, pass[0].Index)
						continue
					}
				}
			}
			in := randomIntent(d, r)
			if d.Kind == decision.KPriority && len(in.Choices) == 1 && d.Options[in.Choices[0]].Kind == "concede" {
				in.Choices[0] = ofKind(d, "pass")[0].Index
			}
			if g.Submit(in) != nil && g.Submit(fewestPicks(g, d)) != nil {
				break
			}
		}
	}
}

func floating(g *Game, p state.PlayerID) (n int) {
	for _, x := range g.Board().Players[p].Pool {
		n += int(x)
	}
	return n
}

// TestUnpaidKicker: Expel the Unworthy ({1}{W}, kicker {2}{W}) with four lands shows the kicked cast one mana short, and with five
// offers it. A person cast it unkicked because the menu had shown one way only (26 Dec 2026).
func TestUnpaidKicker(t *testing.T) {
	missing := map[int]string{}
	unpaidGames(t, map[string]int{"Expel the Unworthy": 12, "Healer's Hawk": 10, "Plains": 18}, 6, func(g *Game, d *decision.Decision, un []decision.PotentialAction) {
		lands := 0
		for _, o := range d.Options {
			if o.Kind == "activate" {
				lands++
			}
		}
		if floating(g, d.Player) > 0 {
			return
		}
		for _, a := range un {
			if a.Mode != "kicked" {
				t.Errorf("unpaid %+v", a)
				continue
			}
			missing[lands] = a.Missing
			if a.Cost != "3 W W" || a.Missing != fmt.Sprint(5-lands) && lands > 1 || *a.Payable {
				t.Errorf("%d lands: %+v", lands, a)
			}
		}
		if lands >= 5 && len(un) > 0 {
			t.Errorf("%d lands pay for %+v", lands, un)
		}
	})
	if missing[4] != "1" || missing[2] != "3" {
		t.Errorf("missing by number of lands: %v", missing)
	}
}

// TestUnpaidPlaysAreExtra: over many cards, a way that can't be paid for belongs to a card of the hand with a play on offer and is not itself on
// offer. UNPAID_OUT writes what each card showed.
func TestUnpaidPlaysAreExtra(t *testing.T) {
	seen := map[string]bool{}
	for _, names := range [][]string{
		{"Angel of the Ruins", "Wastescape Battlemage", "Flare of Malice", "Ondu Knotmaster", "Nulldrifter", "Perilous Landscape"},
		{"Fangs of Kalonia", "Twisted Riddlekeeper", "Drowner of Truth", "Frogmyr Enforcer", "Nyxborn Hydra", "Boggart Trawler"},
		{"Kappa Cannoneer", "Consign to Memory", "Gravedig", "Decree of Justice", "Glasswing Grace", "Flare of Duplication"},
	} {
		deck := map[string]int{"Plains": 5, "Island": 5, "Swamp": 5, "Mountain": 5, "Forest": 5, "Eldrazi Ravager": 1}
		for _, n := range names {
			deck[n] = 4
		}
		unpaidGames(t, deck, 5, func(g *Game, d *decision.Decision, un []decision.PotentialAction) {
			for _, a := range un {
				live, same := false, false
				for _, o := range d.Options {
					live = live || o.Obj == a.Obj && o.Kind != "activate"
					same = same || o.Obj == a.Obj && o.Kind == a.Kind && o.Mode == a.Mode && o.AltCostIndex == a.AltCostIndex && o.Ability == a.Ability
				}
				for _, pa := range d.PaymentActions {
					live = live || pa.Cast.Object == a.Obj
					same = same || pa.Cast.Object == a.Obj && a.Kind == "cast" && strings.TrimPrefix(a.Label, "Cast ") == pa.Label
				}
				if !live || same || g.Board().Obj(a.Obj).Zone != state.ZHand {
					t.Errorf("live %v, on offer %v: %+v", live, same, a)
				}
				seen[fmt.Sprintf("%s\t%s/%d\t%s\t%s", a.Label, a.Mode, a.AltCostIndex, a.Cost, a.Missing)] = true
			}
		})
	}
	var lines []string
	for l := range seen {
		lines = append(lines, l)
	}
	sort.Strings(lines)
	if out := os.Getenv("UNPAID_OUT"); out != "" {
		if err := os.WriteFile(out, []byte(strings.Join(lines, "\n")+"\n"), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	for _, want := range []string{"Cast Flare of Malice (alternative cost)\t/1\t\t", "Angel of the Ruins", "Cast Nulldrifter\t"} {
		if !strings.Contains(strings.Join(lines, "\n"), want) {
			t.Errorf("never saw %q", want)
		}
	}
}
