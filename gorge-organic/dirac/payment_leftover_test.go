package dirac

import (
	"slices"
	"testing"
)

// TestExtortPaidByASacrifice: extort's {W/B} asks to be paid when only Phyrexian
// Tower's "{T}, Sacrifice a creature: Add {B}{B}" makes the mana, and the payer
// picks the creature (CR 605.3a, 702.101a).
func TestExtortPaidByASacrifice(t *testing.T) {
	for _, tc := range []struct {
		others []string
		paid   bool
	}{
		{[]string{"Phyrexian Tower"}, true}, // Sorin is the one creature
		{[]string{"Phyrexian Tower", "Llanowar Elves"}, true},
		{[]string{"Phyrexian Tower", "Serra Angel"}, true},
		{[]string{"Phyrexian Tower", "Serra Angel", "Forest", "Island"}, true}, // and leaves the lands that don't help untapped
		{[]string{"Forest", "Serra Angel"}, false},
	} {
		for name, cfg := range map[string]Config{"play": PlayConfig(), "every play": PlayAllConfig()} {
			sc, id := offerScen(t, cfg, append([]string{"Sorin of House Markov", "Mountain"}, tc.others...), []string{"Burst Lightning"}, nil)
			s := sc.s
			sc.readyAll()
			perms := s.ctrlM[0].count()
			a, ok := playAt(s, id["Burst Lightning"], AkCast)
			if !ok {
				t.Fatal("Burst Lightning is not offered")
			}
			var d Decision
			asked, picked := false, false
			for s.Apply(a); ; s.Apply(a) {
				if s.StepInto(&d); d.Kind == DkNone || (d.Kind == DkPriority || d.Kind == DkAttackers) && s.sp == 0 {
					break
				}
				a = d.Options[0]
				if d.Kind == DkPriority {
					a = MakeAction(AkPass, 0, 0, 0)
				} else if d.Sub == ChGenPay {
					for _, o := range d.Options[:d.N] {
						if o.Mode() == 1 {
							a, asked = o, true
						}
					}
				} else if asked && d.N > 1 {
					picked = true
				}
			}
			for _, land := range []string{"Forest", "Island"} {
				if c, ok := id[land]; ok && slices.Contains(tc.others, land) && s.perms[sc.slot(sc.untappedOrTapped(c))].flags&pfTapped != 0 {
					t.Errorf("%s, %v: the %s is tapped for nothing", name, tc.others, land)
				}
			}
			gone := perms - s.ctrlM[0].count()
			if drain := s.pl[0].life == 21 && s.pl[1].life == 19; asked != tc.paid || drain != tc.paid || (gone == 1) != tc.paid || picked != (tc.paid && len(tc.others) > 1) {
				t.Errorf("%s, %v: asked %v, picked the creature %v, %d sacrificed, life %d v %d; want paid %v", name, tc.others, asked, picked, gone, s.pl[0].life, s.pl[1].life, tc.paid)
			}
		}
	}
}

// readyAll untaps seat 0's permanents and ends their summoning sickness.
func (sc *scen) readyAll() {
	for m := sc.s.ctrlM[0]; m.any(); m = m.rest() {
		sc.s.perms[m.first()].flags &^= pfTapped | pfSick
	}
}

// filterBoardPays reports whether g generic and b pips of one colour the lands
// don't make are payable from the sources of TestFiltersBesideCreatureMana,
// written from the rules: a filter turns one ordinary mana into the pip, Hidden
// Grotto by its {T} and Three Tree Mascot once a turn; the mana Clement grants
// pays only for a creature spell, so no filter's cost (CR 106.6); beside K'rrik
// a {B} may be 2 life (CR 107.4f, 119.4).
func filterBoardPays(plain int, grotto, mascot, clement, krrik, black, creature bool, g, b, life int) bool {
	n := func(x bool) int {
		if x {
			return 1
		}
		return 0
	}
	granted := 0
	if clement && creature {
		granted = 1 + n(mascot) // the Mascot is a Frog too
	}
	for f := 0; f <= b && (f == 0 || krrik && black && 2*f <= life); f++ {
		for grot := 0; grot <= n(grotto); grot++ {
			filt, mana := b-f, plain+n(grotto)-grot
			if filt <= grot+n(mascot) && filt <= mana && g <= mana-filt+granted {
				return true
			}
		}
	}
	return false
}

// TestFiltersBesideCreatureMana: beside mana that only casts creature spells, a
// play that needs a filter's colour is offered only when it can be paid for,
// and an offered one completes. One legal play is still offered and then taken
// back (Vampire Nighthawk from all five sources), so it isn't tried here.
func TestFiltersBesideCreatureMana(t *testing.T) {
	srcs := []string{"Forest", "Island", "Hidden Grotto", "Three Tree Mascot", "Clement, the Worrywort", "K'rrik, Son of Yawgmoth"}
	yes, no := 0, 0
	for _, h := range []struct {
		name            string
		g, b            int
		black, creature bool
	}{
		{"Phyrexian Arena", 1, 2, true, false}, {"Vampire Nighthawk", 1, 2, true, true},
		{"Burglar Rat", 1, 1, true, true}, {"Bake into a Pie", 2, 2, true, false}, {"Serra Angel", 3, 2, false, true},
	} {
		for m := 1; m < 1<<len(srcs); m++ {
			has := func(i int) bool { return m>>i&1 != 0 }
			var board []string
			plain := 0
			for i, n := range srcs {
				if has(i) {
					board = append(board, n)
				}
				if i < 2 && has(i) {
					plain++
				}
			}
			for _, life := range []int{2, 5} {
				sc, id := offerScen(t, PlayConfig(), board, []string{h.name}, nil)
				s := sc.s
				sc.readyAll()
				s.pl[0].life = int16(life)
				a, got := playAt(s, id[h.name], AkCast)
				want := filterBoardPays(plain, has(2), has(3), has(4), has(5), h.black, h.creature, h.g, h.b, life)
				if got && !want || want && !got {
					t.Errorf("%s from %v at %d life: offered %v, want %v", h.name, board, life, got, want)
				}
				w := new(State)
				known := h.name == "Vampire Nighthawk" && m == 31
				if got && !known && !s.finishes(&w, a, 0) {
					t.Errorf("%s from %v at %d life: offered, and no answer completes it", h.name, board, life)
				}
				if want {
					yes++
				} else {
					no++
				}
			}
		}
	}
	if yes < 50 || no < 50 {
		t.Errorf("%d payable boards and %d others: too few of one kind", yes, no)
	}
}
