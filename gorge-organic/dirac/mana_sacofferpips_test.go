package dirac

import "testing"

// leastLife casts card and plays every line of answers: the least life one of
// them takes, -1 when none completes the cast.
func leastLife(s *State, card CardID) int {
	best := -1
	var walk func(s *State, a Action, undos uint8, life int16)
	walk = func(s *State, a Action, undos uint8, life int16) {
		w := new(State)
		w.CopyFrom(s)
		w.Apply(a)
		var d Decision
		w.StepInto(&d)
		if d.Kind != DkNone && d.Kind != DkPriority {
			for _, b := range d.Options[:d.N] {
				walk(w, b, undos, life)
			}
			return
		}
		if n := int(life - w.pl[0].life); w.undos == undos && (best < 0 || n < best) {
			best = n
		}
	}
	if a, ok := playAt(s, card, AkCast); ok {
		walk(s, a, s.undos, s.pl[0].life)
	}
	return best
}

// TestTowerPaysPhyrexianPips: a pip that life may pay can be paid with Phyrexian
// Tower's {B}{B} as well (CR 107.4f, 605.3a). The bots' menu lists the Tower's
// sacrifice by itself when it leaves less life to pay.
func TestTowerPaysPhyrexianPips(t *testing.T) {
	const tower = "Phyrexian Tower"
	for _, tc := range []struct {
		name         string
		card         string
		board        []string
		offered      bool
		before, with int // the least life the cast takes, without the sacrifice first and after it
	}{
		{"K'rrik, two Swamps", "K'rrik, Son of Yawgmoth", []string{tower, "Savannah Lions", "Swamp", "Swamp", "Forest", "Forest", "Forest"}, true, 2, 0},
		{"K'rrik, one Swamp", "K'rrik, Son of Yawgmoth", []string{tower, "Savannah Lions", "Swamp", "Forest", "Forest", "Forest", "Forest"}, true, 4, 0},
		{"K'rrik, enough Swamps", "K'rrik, Son of Yawgmoth", []string{tower, "Savannah Lions", "Swamp", "Swamp", "Swamp", "Forest", "Forest", "Forest"}, false, 0, 0},
		{"Dismember on the creature that stays", "Dismember", []string{tower, "Savannah Lions", "Savannah Lions", "Forest"}, true, 4, 0},
		{"beside K'rrik, {B}{G}", "Wight of the Reliquary", []string{"K'rrik, Son of Yawgmoth", tower, "Savannah Lions", "Forest"}, true, 2, 0},
	} {
		for _, off := range []bool{false, true} {
			cfg := PlayAllConfig()
			cfg.NoElide = true
			sc, id := offerScen(t, cfg, tc.board, []string{tc.card}, nil)
			s := sc.s
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				s.perms[m.first()].flags &^= pfTapped
			}
			DebugSacWaysLifeOnly = off
			a, ok := playAt(s, id[tower], AkActivate)
			DebugSacWaysLifeOnly = false
			if off {
				if ok && tc.card == "K'rrik, Son of Yawgmoth" {
					t.Errorf("%s: the Tower is offered with the switch off", tc.name)
				}
				continue
			}
			if DebugSolver { // it pays with the Tower inside the cast
				if got := leastLife(s, id[tc.card]); ok || got != tc.with {
					t.Errorf("%s: the cast takes %d life, want %d; the Tower's sacrifice offered %v, want false", tc.name, got, tc.with, ok)
				}
				continue
			}
			if got := leastLife(s, id[tc.card]); got != tc.before {
				t.Errorf("%s: the cast takes %d life, want %d", tc.name, got, tc.before)
			}
			if ok != tc.offered {
				t.Errorf("%s: the Tower's sacrifice offered %v, want %v", tc.name, ok, tc.offered)
			}
			if !ok {
				continue
			}
			var d Decision
			s.Apply(a)
			s.StepInto(&d)
			for d.Kind == DkChoose { // the creature: not K'rrik
				b := d.Options[0]
				for _, o := range d.Options[:d.N] {
					if s.objs[Obj(o.Target())].card == id["Savannah Lions"] || s.objs[Obj(o.Source())].card == id["Savannah Lions"] {
						b = o
					}
				}
				s.Apply(b)
				s.StepInto(&d)
			}
			if got := leastLife(s, id[tc.card]); got != tc.with {
				t.Errorf("%s: after the sacrifice the cast takes %d life, want %d", tc.name, got, tc.with)
			}
		}
	}
}
