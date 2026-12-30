package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestArenaOfGloryOffered: from untapped lands a player offered every play may exert Arena of Glory and cast a creature with
// haste. Expected results from the card: "{R}, {T}, Exert this land: Add {R}{R}. If any of that mana is spent on a creature
// spell, it gains haste until end of turn. (An exerted permanent won't untap during your next untap step.)"
func TestArenaOfGloryOffered(t *testing.T) {
	const arena, creature = "Arena of Glory", "Firebrand Archer" // {1}{R}, no haste of its own
	for _, tc := range []struct {
		name  string
		board []string
		hand  string
		float bool // an {R} floats
		cfg   Config
		want  bool
	}{
		{"a Mountain", []string{arena, "Mountain"}, creature, false, PlayAllConfig(), true},
		{"a two-colour land", []string{arena, "Forest", "Rugged Highlands"}, creature, false, PlayAllConfig(), true},
		{"{R} floats", []string{arena}, creature, true, PlayAllConfig(), true},
		{"no other red source", []string{arena, "Forest", "Forest", "Forest", "Forest"}, creature, false, PlayAllConfig(), false},
		{"a land short", []string{arena}, creature, false, PlayAllConfig(), false},
		{"no creature spell", []string{arena, "Mountain", "Mountain"}, "Galvanic Discharge", false, PlayAllConfig(), false},
		{"none of the mana can pay for the creature", []string{arena, "Mountain", "Forest"}, "Llanowar Elves", false, PlayAllConfig(), false},
		{"the narrow menu", []string{arena, "Mountain", "Mountain"}, creature, false, PlayConfig(), false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			deck := []cardset.Entry{{Name: "Plains", Count: 1}}
			seen := map[string]bool{"Plains": true}
			for _, n := range append([]string{tc.hand}, tc.board...) {
				if !seen[n] {
					seen[n] = true
					deck = append(deck, cardset.Entry{Name: n, Count: 1})
				}
			}
			tbl, da, _, err := cardsettest.Set(t, "fdnblbmh3").Matchup(deck, deck)
			if err != nil {
				t.Fatal(err)
			}
			id := map[string]CardID{}
			for _, c := range da {
				id[tbl.Cards[c].Name] = c
			}
			sc := newScenTableLib(t, tbl, id["Plains"], tc.cfg)
			var land Obj
			for _, n := range tc.board {
				o := sc.perm(id[n], 0)
				sc.s.perms[sc.slot(o)].flags &^= pfTapped
				if n == arena {
					land = o
				}
			}
			card := sc.hand(id[tc.hand], 0)
			if tc.float {
				sc.s.pl[0].pool[kop.R] = 1
			}
			exert := func(d Decision) (Action, bool) {
				for _, a := range d.Options[:d.N] {
					if a.Kind() == AkActivate && a.Source() == TCode(land) {
						return a, true
					}
				}
				return 0, false
			}
			a, ok := exert(sc.s.Step())
			if ok != tc.want {
				t.Fatalf("offered %v, want %v", ok, tc.want)
			}
			if !ok {
				return
			}
			DebugNoHasteLandOffer = true
			_, off := exert(sc.s.Step())
			DebugNoHasteLandOffer = false
			if off {
				t.Error("offered with the switch off")
			}
			sc.s.Apply(a)
			if got := sc.s.pl[0].pool[kop.R]; got != 2 {
				t.Fatalf("%d {R} floats, want 2", got)
			}
			if f := sc.s.perms[sc.slot(land)].flags; f&(pfTapped|pfSkipUntap) != pfTapped|pfSkipUntap {
				t.Fatal("not tapped and exerted")
			}
			d := sc.s.Step()
			for _, x := range d.Options[:d.N] {
				if x.Kind() == AkCast && x.Source() == TCode(card) {
					a = x
				}
			}
			if a.Kind() != AkCast {
				t.Fatal("the creature is not on the menu after the exert")
			}
			sc.s.Apply(a)
			for i := 0; i < 20 && !sc.onBF(card); i++ {
				d = sc.s.Step()
				pick := d.Options[0]
				for _, x := range d.Options[:d.N] {
					if x.Kind() == AkPass {
						pick = x
					}
				}
				sc.s.Apply(pick)
			}
			if !sc.onBF(card) {
				t.Fatal("the creature did not enter")
			}
			if sc.s.kw(sc.k, sc.slot(card))&kop.KwHaste == 0 {
				t.Error("no haste")
			}
		})
	}
}
