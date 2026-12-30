package adapter

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/engine/view"
)

func onBattlefield(v *view.View, name string) *view.CardView {
	for i := range v.Players {
		for j := range v.Players[i].Battlefield {
			if c := &v.Players[i].Battlefield[j]; c.Name == name {
				return c
			}
		}
	}
	return nil
}

// Static Prison exiles a permanent until it leaves; the card must be found by id in
// its owner's exile, by both seats, and go when the Prison does.
func TestExiledCardIsLinkedToItsExiler(t *testing.T) {
	linked := false
	mh3LabelGames(t, map[string]int{"Plains": 20, "Static Prison": 20}, map[string]int{"Forest": 18, "Nyxborn Hydra": 22}, func(g *Game) bool {
		v := seatView(g, 1)
		c := onBattlefield(&v, "Static Prison")
		if c == nil || len(c.ExiledCards) == 0 {
			return false
		}
		for _, x := range v.Players[1].Exile {
			linked = linked || x.ID == c.ExiledCards[0]
		}
		return linked
	})
}

// Boggart Trawler's graveyard is gone for good: it is not shown under the Trawler.
func TestSweptGraveyardIsNotLinked(t *testing.T) {
	seen := 0
	mh3LabelGames(t, map[string]int{"Swamp": 14, "Boggart Trawler": 26}, map[string]int{"Forest": 12, "Mountain": 12, "Galvanic Discharge": 16}, func(g *Game) bool {
		v := seatView(g, 0)
		for i := range g.exiled {
			if len(g.exiled[i]) == 0 {
				continue
			}
			seen++
			if c := onBattlefield(&v, "Boggart Trawler"); c != nil && len(c.ExiledCards) > 0 {
				t.Errorf("Boggart Trawler shows %v", c.ExiledCards)
			}
		}
		return seen > 0
	})
}

// An attack on a planeswalker names it, for both seats, so the table can draw
// the line to the card; an attack on a player names no permanent.
func TestAttackNamesThePlaneswalker(t *testing.T) {
	walker, player := false, false
	mh3LabelGames(t, map[string]int{"Plains": 20, "Ajani, Caller of the Pride": 20}, map[string]int{"Mountain": 18, "Goblin Boarders": 22}, func(g *Game) bool {
		for seat := state.PlayerID(0); seat < 2; seat++ {
			v := seatView(g, seat)
			for _, c := range v.Players[1].Battlefield {
				if !c.Attacking {
					continue
				}
				if !c.AttackingPermanent {
					player = true
					if c.AttackedPermanent != 0 {
						t.Fatalf("attacks a player, but names %d", c.AttackedPermanent)
					}
					continue
				}
				named := ""
				for _, w := range append(slices.Clone(v.Players[0].Battlefield), v.Players[0].Graveyard...) {
					if w.ID == c.AttackedPermanent {
						named = w.Name
					}
				}
				// it may have died in this combat, with the attackers still in it
				if named != "Ajani, Caller of the Pride" {
					t.Fatalf("seat %d: the attacked permanent %d is %q", seat, c.AttackedPermanent, named)
				}
				walker = walker || onBattlefield(&v, named) != nil
			}
		}
		return walker && player
	})
}

// Reef Worm leaves a Fish behind, the Fish a Whale and the Whale a Kraken. Each
// token brings its own words, for both seats: its name cannot be looked up. A
// card that is no token brings none.
func TestTokensBringTheirRules(t *testing.T) {
	want := map[string]string{
		"Fish Token":   `When this token dies, create a 6/6 blue Whale creature token with "When this token dies, create a 9/9 blue Kraken creature token."`,
		"Whale Token":  "When this token dies, create a 9/9 blue Kraken creature token.",
		"Kraken Token": "",
	}
	seen := map[string]bool{}
	mh3LabelGames(t, map[string]int{"Island": 18, "Reef Worm": 22}, map[string]int{"Mountain": 14, "Swamp": 8, "Galvanic Discharge": 10, "Fell": 8}, func(g *Game) bool {
		for seat := state.PlayerID(0); seat < 2; seat++ {
			v := seatView(g, seat)
			for i := range v.Players {
				for _, c := range v.Players[i].Battlefield {
					if !c.IsToken && c.RulesText != "" {
						t.Fatalf("%s is no token and brings %q", c.Name, c.RulesText)
					}
					if text, ok := want[c.Name]; ok {
						seen[c.Name] = true
						if c.RulesText != text {
							t.Fatalf("%s says %q", c.Name, c.RulesText)
						}
					}
				}
			}
		}
		return len(seen) == len(want)
	})
}
