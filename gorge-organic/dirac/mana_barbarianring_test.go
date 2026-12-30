package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// mh3LandScen is seat 0's main phase on a table with the named cards.
func mh3LandScen(t *testing.T, autopay bool) (*scen, map[string]CardID) {
	t.Helper()
	deck := []cardset.Entry{{Name: "Mountain", Count: 30}}
	for _, n := range []string{"Barbarian Ring", "Phyrexian Tower", "Galvanic Discharge", "Accursed Marauder", "Ashling, Flame Dancer", "Forest"} {
		deck = append(deck, cardset.Entry{Name: n, Count: 1})
	}
	tbl, da, _, err := cardsettest.Set(t, "fdnblbmh3").Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for _, c := range da {
		id[tbl.Cards[c].Name] = c
	}
	return newScenTableLib(t, tbl, id["Mountain"], Config{NoElide: true, GorgeAutopaySurface: autopay}), id
}

// TestBarbarianRing: "{T}: Add {R}. Barbarian Ring deals 1 damage to you."
// and "Threshold -- {R}, {T}, Sacrifice Barbarian Ring: It deals 2 damage to
// any target. Activate only if there are seven or more cards in your
// graveyard."
func TestBarbarianRing(t *testing.T) {
	for _, tc := range []struct {
		name  string
		grave int
		other bool // a Mountain pays the {R}
		want  bool
	}{
		{"six cards", 6, true, false},
		{"seven cards", 7, true, true},
		{"seven cards, the Ring cannot pay its own {R}", 7, false, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			sc, id := mh3LandScen(t, true)
			ring := sc.perm(id["Barbarian Ring"], 0)
			if tc.other {
				sc.perm(id["Mountain"], 0)
			}
			sc.grave(id["Forest"], 0, tc.grave)
			sc.grave(id["Forest"], 1, 9) // the opponent's graveyard does not count
			ab := -1
			for i, a := range sc.k.t.Cards[id["Barbarian Ring"]].Abilities {
				if a.Kind == kop.AbActivated {
					ab = i
				}
			}
			if ab < 0 {
				t.Fatal("precondition: no activated ability")
			}
			if got := sc.activateOffered(ring, uint8(ab)); got != tc.want {
				t.Fatalf("offered %v, want %v", got, tc.want)
			}
			if !tc.want {
				return
			}
			sc.activateAb(ring, uint8(ab))
			d := sc.s.Step()
			face := -1
			for i := 0; i < int(d.N); i++ {
				if a := d.Options[i]; a.Kind() == AkTarget && a.Target() == PlayerTarget0+1 {
					face = i
				}
			}
			if face < 0 {
				t.Fatalf("the opponent is no target: %v", d.Options[:d.N])
			}
			sc.s.Apply(d.Options[face])
			sc.passBoth(t)
			if a, b := sc.s.pl[0].life, sc.s.pl[1].life; a != 20 || b != 18 {
				t.Fatalf("life %d and %d, want 20 and 18", a, b)
			}
			if z := sc.s.objs[ring].zone; z != kop.ZoneGraveyard {
				t.Fatalf("the Ring is in zone %d, want the graveyard", z)
			}
		})
	}
	for _, other := range []bool{false, true} {
		sc, id := mh3LandScen(t, true)
		sc.perm(id["Barbarian Ring"], 0)
		want := int32(19)
		if other { // a Mountain is tapped first
			sc.perm(id["Mountain"], 0)
			want = 20
		}
		tgt := sc.perm(id["Ashling, Flame Dancer"], 1)
		sc.do(t, AkCast, TCode(sc.hand(id["Galvanic Discharge"], 0)), scAny)
		sc.do(t, AkTarget, scAny, TCode(tgt))
		sc.s.Step()
		if got := int32(sc.s.pl[0].life); got != want {
			t.Fatalf("Mountain %v: life %d after {R}, want %d", other, got, want)
		}
	}
}

// TestPhyrexianTowerSacrifice: "{T}, Sacrifice a creature: Add {B}{B}" pays
// for a {1}{B} creature with a creature of its controller's alone (CR 701.21a).
// (The narrower autopay surface withholds the cast on both engines, as it does
// Konrad's activation in TestOtherSacPlanDefersTowerProduction.)
func TestPhyrexianTowerSacrifice(t *testing.T) {
	for _, tc := range []struct {
		name         string
		mine, theirs bool
		want         bool
	}{
		{"no creature", false, false, false},
		{"the opponent's creature", false, true, false},
		{"its controller's creature", true, true, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			sc, id := mh3LandScen(t, false)
			tower := sc.perm(id["Phyrexian Tower"], 0)
			var mine, theirs Obj
			if tc.mine {
				mine = sc.perm(id["Ashling, Flame Dancer"], 0)
			}
			if tc.theirs {
				theirs = sc.perm(id["Ashling, Flame Dancer"], 1)
			}
			spell := sc.hand(id["Accursed Marauder"], 0)
			if got := sc.castsOf(spell); got != tc.want {
				t.Fatalf("offered %v, want %v", got, tc.want)
			}
			if !tc.want {
				return
			}
			sc.do(t, AkCast, TCode(spell), scAny)
			if sc.s.objs[mine].zone != kop.ZoneGraveyard || !sc.onBF(theirs) || sc.s.perms[sc.slot(tower)].flags&pfTapped == 0 {
				t.Fatal("want the Tower tapped, its controller's creature sacrificed and the opponent's left alone")
			}
		})
	}
}
