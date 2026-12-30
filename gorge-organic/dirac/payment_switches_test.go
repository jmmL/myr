package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// playAt is the first cast or activation of card c on s's menu.
func playAt(s *State, c CardID, kind ActionKind) (Action, bool) {
	var d Decision
	s.StepInto(&d)
	for _, a := range d.Options[:d.N] {
		if a.Kind() == kind && s.objs[Obj(a.Source())].card == c {
			return a, true
		}
	}
	if DebugSolver && s.offerAll(s.prio) {
		return soloFirst(s, &d, func(a Action) bool { return a.Kind() == kind && s.objs[Obj(a.Source())].card == c }, 3)
	}
	return 0, false
}

// soloFirst looks for the play behind the sacrifices for mana that are offered
// by themselves because they change the board (mana_solversolo.go), and leaves s
// where it is offered. (A sacrifice moves no card that want asks after.)
func soloFirst(s *State, d *Decision, want func(Action) bool, left int) (Action, bool) {
	k := s.k()
	var act Action
	ok := false
	for _, solo := range d.Options[:d.N] {
		if ok || left == 0 || !s.sacSoloAct(k, solo) && !s.freeHostAct(k, solo) {
			continue
		}
		from := new(State)
		from.CopyFrom(s)
		soloWalk(from, solo, func(w *State, e *Decision) {
			if ok {
				return
			}
			for _, a := range e.Options[:e.N] {
				if want(a) {
					act, ok = a, true
				}
			}
			if !ok {
				act, ok = soloFirst(w, e, want, left-1)
			}
			if ok {
				s.CopyFrom(w)
			}
		})
	}
	return act, ok
}

// TestNightmareNeedsATarget: "Pay X {E}, Sacrifice a creature, Return Chthonian
// Nightmare to its owner's hand: Return target creature card with mana value X
// from your graveyard to the battlefield." With no card some payable X can
// target, it can't be activated (CR 601.2c, 602.2b).
func TestNightmareNeedsATarget(t *testing.T) {
	for _, tc := range []struct {
		energy    uint8
		off, want bool
	}{{5, false, true}, {4, false, false}, {4, true, true}} {
		DebugOfferNoXTarget = tc.off
		for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} { // the narrow and the wide menu
			if notSolver(cfg, tc.off) {
				continue
			}
			sc, id := offerScen(t, cfg, []string{"Chthonian Nightmare", "Llanowar Elves"}, nil, []string{"Serra Angel"})
			sc.s.g.energy[0] = tc.energy
			_, got := playAt(sc.s, id["Chthonian Nightmare"], AkActivate)
			if got != tc.want {
				t.Errorf("Serra Angel in the graveyard, %d energy, switch %v, offerAll %d: offered %v, want %v", tc.energy, tc.off, cfg.OfferAll, got, tc.want)
			}
		}
		DebugOfferNoXTarget = false
	}
}

// TestEnergyNamedIsPaid: Wrath of the Skies: "You get X {E}, then you may pay
// one or more {E}." Naming the amount pays it: nobody asks a second time.
func TestEnergyNamedIsPaid(t *testing.T) {
	run := func() (asked int, left uint8) {
		sc, id := offerScen(t, PlayAllConfig(), []string{"Plains", "Plains", "Plains", "Plains"}, []string{"Wrath of the Skies"}, nil)
		s := sc.s
		a, ok := playAt(s, id["Wrath of the Skies"], AkCast)
		if !ok {
			t.Fatal("Wrath of the Skies is not offered")
		}
		var d Decision
		for s.Apply(a); s.sp != 0 || s.ctl == ctlBuild; s.Apply(a) {
			if s.StepInto(&d); d.Kind == DkNone {
				break
			}
			a = d.Options[d.N-1] // the largest X, the largest payment
			if d.Kind == DkPriority {
				if s.sp == 0 {
					break
				}
				a = MakeAction(AkPass, 0, 0, 0)
			} else {
				asked++
			}
		}
		return asked, s.g.energy[0]
	}
	asked, left := run()
	DebugEnergyMustAsked = true
	again, _ := run()
	DebugEnergyMustAsked = false
	if left != 0 || again != asked+1 {
		t.Errorf("%d questions and %d energy left; asked again: %d questions", asked, left, again)
	}
}

// TestImproviseKeepsTriggers: Idol of False Gods: "Whenever another Eldrazi you
// control dies, put a +1/+1 counter on Idol of False Gods." Tapped for Kappa
// Cannoneer's improvise it still sees each Spawn sacrificed for the same spell.
func TestImproviseKeepsTriggers(t *testing.T) {
	run := func() (done, missed int) {
		board := []string{"Island", "Idol of False Gods", offerSpawn, offerSpawn, offerSpawn, offerSpawn}
		sc, id := offerScen(t, PlayAllConfig(), board, []string{"Kappa Cannoneer"}, nil)
		a, ok := playAt(sc.s, id["Kappa Cannoneer"], AkCast)
		if !ok {
			t.Fatal("Kappa Cannoneer is not offered")
		}
		w, r := new(State), coverRNG(7)
		for range 100 {
			w.CopyFrom(sc.s)
			undos := w.undos
			var d Decision
			for w.Apply(a); ; {
				if w.StepInto(&d); d.Kind == DkNone || d.Kind == DkPriority && w.sp == 0 {
					break
				}
				if d.Kind == DkPriority {
					w.Apply(MakeAction(AkPass, 0, 0, 0))
				} else {
					w.Apply(d.Options[r.n(int(d.N))])
				}
			}
			if w.undos != undos {
				continue
			}
			done++
			spawns, counters := 4, 0
			for m := w.ctrlM[0]; m.any(); m = m.rest() {
				switch w.cardAt(m.first()) {
				case id[offerSpawn]:
					spawns--
				case id["Idol of False Gods"]:
					counters = int(w.perms[m.first()].ctrN(w, int(kop.CtrP1P1)))
				}
			}
			if counters != spawns {
				missed++
			}
		}
		return done, missed
	}
	done, missed := run()
	DebugHeldListenersMissed = true
	_, off := run()
	DebugHeldListenersMissed = false
	if done == 0 || missed != 0 || off == 0 && !DebugSolver {
		t.Errorf("%d casts, %d with a trigger missed; with the switch %d", done, missed, off)
	}
}
