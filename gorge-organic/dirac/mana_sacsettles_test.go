package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// randomCasts plays the offered plays of o that is accepts tries times from sc with random answers, the biggest X each time, and
// calls done with the state at the first priority after each, with the X chosen (-1 for none) and what was tapped for convoke.
func randomCasts(t *testing.T, sc *scen, o Obj, is func(Action) bool, tries int, done func(w *State, x int, convoked map[Obj]bool)) {
	t.Helper()
	for seed := range uint64(tries) {
		w, q := new(State), coverRNG(seed+1)
		w.CopyFrom(sc.s)
		var d Decision
		w.StepInto(&d)
		var acts []Action
		for _, a := range d.Options[:d.N] {
			if a.Source() == TCode(o) && is(a) {
				acts = append(acts, a)
			}
		}
		if len(acts) == 0 {
			t.Fatal("the play is not offered")
		}
		w.Apply(acts[q.n(len(acts))])
		x, convoked := -1, map[Obj]bool{}
		for range 60 {
			if w.StepInto(&d); d.Kind == DkPriority || d.Kind == DkNone {
				break
			}
			b := d.Options[q.n(int(d.N))]
			if d.Kind == DkChoose && d.Sub == ChX {
				for _, y := range d.Options[:d.N] {
					if int(y.Mode()) > x {
						x, b = int(y.Mode()), y
					}
				}
			}
			if d.Kind == DkChoose && d.Sub == ChGenConvoke && b.Kind() != AkDone {
				convoked[Obj(b.Source())] = true
			}
			w.Apply(b)
		}
		done(w, x, convoked)
	}
}

// TestSacrificeForManaSettlesAfterTheCast: Furnace Hellkite cast by the retrace Six grants, with Six, wearing Lion Umbra, sacrificed to
// Phyrexian Tower for its mana. State-based actions wait until the cast is complete (CR 601.2g-i, 704.3), so the discarded land is
// in the graveyard before the Aura.
func TestSacrificeForManaSettlesAfterTheCast(t *testing.T) {
	const hellkite, umbra, tower = "Furnace Hellkite", "Lion Umbra", "Phyrexian Tower"
	for _, early := range []bool{false, true} {
		if DebugSolver && early {
			break // a switch of the payment the solver replaces
		}
		DebugSacSettlesEarly = early
		board := []string{"Six", umbra, tower}
		for range 5 {
			board = append(board, "Mountain")
		}
		sc, id, o := aeScen(t, PlayAllConfig(), board, "grave", hellkite, "Forest")
		s := sc.s
		var six, aura Slot
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			switch s.cardAt(m.first()) {
			case id["Six"]:
				six = m.first()
			case id[umbra]:
				aura = m.first()
			}
		}
		s.attachTo(sc.k, aura, six)
		s.refreshTy(sc.k)
		sixO, auraO := s.perms[six].obj, s.perms[aura].obj
		var land Obj
		for i := range Obj(s.nobj) {
			if s.objs[i].zone == kop.ZoneHand && s.objs[i].card == id["Forest"] {
				land = i
			}
		}
		right, wrong := 0, 0
		randomCasts(t, sc, o, func(Action) bool { return true }, 60, func(w *State, _ int, _ map[Obj]bool) {
			at := map[Obj]int{}
			for i, g := range w.pl[0].grave[:w.pl[0].graveN] {
				at[g] = i + 1
			}
			if w.objs[o].zone != kop.ZoneStack || at[sixO] == 0 || at[land] == 0 || at[auraO] == 0 {
				return
			}
			if at[sixO] < at[land] && at[land] < at[auraO] {
				right++
			} else {
				wrong++
			}
		})
		if early && wrong == 0 || !early && (right == 0 || wrong != 0) {
			t.Errorf("settling early %v: %d casts with the graveyard in order, %d not", early, right, wrong)
		}
	}
	DebugSacSettlesEarly = false
}

// TestConvokedSpawnMakesNoManaForX: Nyxborn Hydra ({X}{1}{G} to bestow) from exile with Party Thrasher's convoke. An Eldrazi Spawn
// tapped for convoke is not a source of mana too (CR 702.51a). Beside Path of Annihilation a Spawn left alone makes two mana, tapped
// and then sacrificed. So X is never more than the permanents pay, and no cast is taken back.
func TestConvokedSpawnMakesNoManaForX(t *testing.T) {
	const hydra = "Nyxborn Hydra"
	for _, mountains := range []int{1, 2, 5} {
		board := []string{"Party Thrasher", "Path of Annihilation", "Forest", offerSpawn, "Eldrazi Repurposer"}
		for range mountains {
			board = append(board, "Mountain")
		}
		sc, id, o := aeScen(t, PlayAllConfig(), board, "exile", hydra)
		s := sc.s
		*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0, turn: mayWord(s.turn)}
		s.g.nmay++
		var spawn Obj
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			if s.cardAt(m.first()) == id[offerSpawn] {
				spawn = s.perms[m.first()].obj
			}
		}
		best := map[bool]int{}
		randomCasts(t, sc, o, func(a Action) bool { return a.Kind() == AkBestow }, 60, func(w *State, x int, convoked map[Obj]bool) {
			mana := 5 + mountains // Thrasher, Forest and Repurposer one each, the Spawn two
			if convoked[spawn] {
				mana--
			}
			best[convoked[spawn]] = max(best[convoked[spawn]], x+2)
			if w.objs[o].zone != kop.ZoneStack || x+2 > mana {
				t.Errorf("%d Mountains, Spawn convoked %v: X=%d with %d to pay with; the card ends in zone %d", mountains, convoked[spawn], x, mana, w.objs[o].zone)
			}
		})
		if best[true] != 4+mountains || best[false] != 5+mountains {
			t.Errorf("%d Mountains: at most %d paid with the Spawn convoked and %d without, want %d and %d", mountains, best[true], best[false], 4+mountains, 5+mountains)
		}
	}
}
