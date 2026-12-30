package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestBestowedCardIsACreatureOnceItsHostReturns: Distinguished Conjurer exiles Corrupted Shapeshifter, which wears a bestowed
// Springheart Nantuko, and returns it. While its player chooses what it enters as, the Nantuko is attached to nothing, so it is a 1/1
// creature and no Aura (CR 400.7, 702.103f).
func TestBestowedCardIsACreatureOnceItsHostReturns(t *testing.T) {
	const conjurer, shapeshifter, nantuko = "Distinguished Conjurer", "Corrupted Shapeshifter", "Springheart Nantuko"
	for _, old := range []bool{false, true} {
		sc, id, _ := aeScen(t, PlayAllConfig(), []string{conjurer, "Plains", "Plains", "Plains", "Plains", "Plains", shapeshifter}, "hand", nantuko)
		s := sc.s
		var host, src Obj
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			switch sl := m.first(); s.cardAt(sl) {
			case id[shapeshifter]:
				host = s.perms[sl].obj
			case id[conjurer]:
				src = s.perms[sl].obj
			}
		}
		aura := sc.wear(id[nantuko], host)
		DebugBestowOutlivesFlicker = old
		var d Decision
		for s.StepInto(&d); d.Kind != DkPriority; s.StepInto(&d) {
			s.Apply(d.Options[0]) // (the board asks what the Shapeshifter is)
		}
		for _, a := range d.Options[:d.N] {
			if a.Kind() == AkActivate && a.Source() == TCode(src) {
				s.Apply(a)
				break
			}
		}
		asked := false
		for range 20 {
			s.StepInto(&d)
			sl := s.objs[aura].slot
			ty := s.typesAt(sc.k, sl)
			if d.Kind != DkPriority && !s.buildLive() {
				asked = true
				if creature := ty&kop.TCreature != 0 && ty&kop.TAura == 0; creature == old {
					t.Errorf("old %v: the Nantuko is a creature: %v, while the Shapeshifter's choice is asked", old, creature)
				}
				break
			}
			if d.Kind == DkPriority {
				s.Apply(MakeAction(AkPass, 0, 0, 0))
				continue
			}
			b := d.Options[0]
			for _, a := range d.Options[:d.N] {
				if a.Target() == TCode(host) || a.Source() == TCode(host) {
					b = a
				}
			}
			s.Apply(b)
		}
		DebugBestowOutlivesFlicker = false
		if !asked {
			t.Error("the Shapeshifter's choice is not asked")
		}
	}
}
