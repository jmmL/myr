package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestUlalekPaidBesideTwoColourLand: Ulalek, Fused Atrocity ({C/W}{C/U}{C/B}{C/R}{C/G}) with exactly the sources that pay for it,
// Sage of the Unknowable's {C} (only for a colorless spell, CR 106.6) among them, and a land for {U} or {R} ahead of the Island. The
// window gave that land's {U}, had no {R} left, and the cast was taken back (CR 601.2h, 733.1). Every source is needed, so all are tapped.
func TestUlalekPaidBesideTwoColourLand(t *testing.T) {
	const ulalek, sage, cliffs = "Ulalek, Fused Atrocity", "Sage of the Unknowable", "Swiftwater Cliffs"
	defer func() { DebugPipWindowGreedy = false }()
	for _, tc := range []struct {
		board  []string
		greedy bool // the window's own order pays too
	}{
		{[]string{"Forest", "Swamp", sage, cliffs, "Island"}, false},
		{[]string{"Forest", "Swamp", sage, "Island", cliffs}, true},
		{[]string{sage, "Bloodfell Caves", "Swamp", "Island", "Forest"}, false}, // {B} or {R}
	} {
		for _, off := range []bool{false, true} {
			if DebugSolver && off {
				break // a switch of the payment the solver replaces
			}
			DebugPipWindowGreedy = off
			sc, id := neutralScen(t, tc.board, []string{ulalek}, 20, 0, true)
			neutralPlay(t, sc, id[ulalek], AkCast)
			cast := false
			for o := range sc.s.objs {
				cast = cast || sc.s.objs[o].card == id[ulalek] && sc.s.objs[o].zone == kop.ZoneStack
			}
			if want := !off || tc.greedy; cast != want {
				t.Errorf("%v, switch %v: cast %v, want %v", tc.board, off, cast, want)
			}
			if !cast {
				continue
			}
			for m := sc.s.ctrlM[0]; m.any(); m = m.rest() {
				if sc.s.perms[m.first()].flags&pfTapped == 0 {
					t.Errorf("%v: %s is untapped", tc.board, sc.k.t.Cards[sc.s.cardAt(m.first())].Name)
				}
			}
			if sc.s.pl[0].pool != [kop.NumManaKinds]uint8{} {
				t.Errorf("%v: mana left over: %v", tc.board, sc.s.pl[0].pool)
			}
		}
	}
}

// shilgengarScen is the final MH3 check's game 8426 in small: six Blood tokens, Solar Transformer with energy left, and three Swamps, float
// of them already tapped for mana.
func shilgengarScen(t *testing.T, cfg Config, energy, float int) (*scen, Action) {
	const shil, fodder = "Shilgengar, Sire of Famine", "Nyxborn Hydra"
	board := []string{shil, "Solar Transformer", "Swamp", "Swamp", "Swamp"}
	for range 6 {
		board = append(board, fodder)
	}
	sc, id, _ := aeScen(t, cfg, board, "hand", "Forest")
	s := sc.s
	for i := range 7 { // six creatures become Blood, then the six Blood pay
		s.g.energy[0] = uint8(energy)
		a, ok := playAt(s, id[shil], AkActivate)
		if !ok {
			t.Fatalf("activation %d is not offered", i)
		}
		if i == 6 {
			break
		}
		if !finishPlay(s, a) {
			t.Fatalf("sacrifice %d was taken back", i)
		}
	}
	for m := s.ctrlM[0]; m.any() && float > 0; m = m.rest() {
		if p := &s.perms[m.first()]; s.cardAt(m.first()) == id["Swamp"] {
			p.flags |= pfTapped
			s.pl[0].pool[2]++
			float--
		}
	}
	a, ok := playAt(s, id[shil], AkActivate)
	if !ok || s.sp != 0 {
		t.Fatal("the six Blood's ability is not offered")
	}
	return sc, a
}

// pipLines plays a with every way to announce its hybrid pips, the other questions answered with their first option, until the play is on
// the stack or taken back, and calls each with the final state and the number of {W} announced.
func pipLines(s *State, a Action, each func(w *State, white int, undone bool)) {
	undos := s.undos
	var walk func(s *State, a Action, pips, white int)
	walk = func(s *State, a Action, pips, white int) {
		w := new(State)
		w.CopyFrom(s)
		w.Apply(a)
		var d Decision
		w.StepInto(&d)
		if d.Kind == DkPriority || d.Kind == DkNone {
			each(w, white, w.undos != undos)
			return
		}
		if pips == 3 {
			walk(w, d.Options[0], pips, white)
			return
		}
		for _, o := range d.Options[:d.N] {
			n := white
			if o.Mode() == 0 {
				n++
			}
			walk(w, o, pips+1, n)
		}
	}
	walk(s, a, 0, 0)
}

// TestShilgengarPipPaidWithEnergy: Shilgengar, Sire of Famine's "{W/B}{W/B}{W/B}, Sacrifice six Blood tokens" beside three Swamps and
// Solar Transformer. {W} may be announced for one pip (CR 601.2b, 602.2b), and the Transformer's "{T}, Pay {E}: Add one mana of any
// color" pays it. The window took the Transformer's {C}, and the activation was taken back: a person's choice of {W} undid the play, and
// the bots' menu left {W} out.
func TestShilgengarPipPaidWithEnergy(t *testing.T) {
	defer func() { DebugPipWindowGreedy = false }()
	for name, cfg := range map[string]Config{"bots": PlayAllConfig(), "people": PlayConfig()} {
		for _, energy := range []int{0, 1, 2} {
			for _, float := range []int{0, 1, 3} {
				for _, greedy := range []bool{false, true} {
					if notSolver(cfg, greedy) {
						continue
					}
					sc, a := shilgengarScen(t, cfg, energy, float)
					DebugPipWindowGreedy = greedy
					lines, whites, undone := 0, 0, 0
					pipLines(sc.s, a, func(w *State, white int, back bool) {
						lines++
						whites += white
						if back {
							undone++
							return
						}
						if w.sp != 1 || int(w.g.energy[0]) != energy-white {
							t.Errorf("%s, energy %d, float %d, %d white: stack %d, energy left %d", name, energy, float, white, w.sp, w.g.energy[0])
						}
					})
					DebugPipWindowGreedy = false
					if energy > 0 && greedy { // the fault: taken back, or the bots' menu lacks the choice
						if undone == 0 && whites != 0 {
							t.Errorf("%s, energy %d, float %d: the window alone pays", name, energy, float)
						}
						continue
					}
					want, wantW := 1, 0 // {B}{B}{B}
					if energy > 0 {
						want, wantW = 4, 3 // or one {W}, in any place
					}
					if lines != want || whites != wantW || undone != 0 {
						t.Errorf("%s, energy %d, float %d: %d lines, %d with {W}, %d taken back; want %d, %d, 0", name, energy, float, lines, whites, undone, want, wantW)
					}
				}
			}
		}
	}
}
