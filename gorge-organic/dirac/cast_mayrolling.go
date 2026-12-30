package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// A rolling play permission: "exile the top card of your library. You may
// play it until you exile another card with this" (Unstable Amulet, Furious
// Rise). gorge's chain exiles the previous permission's Effect (imprinted on
// the source, ChangeZone Defined$ Imprinted Origin$ Command), clears the
// source's lists, digs one card into exile and registers a permanent
// permission over it that forgets it when it leaves exile, imprinted on the
// source (Effect ImprintOnHost$ True). The kernel keeps the exiled card
// itself on the source's kept list (zone_imprint.go) and its permission as a
// while-exiled record (DurPermanent): ending the old Effect is dropping the
// record of each kept card. A source that left the battlefield keeps nothing
// for its next incarnation (impEnter), so the last card's permission stays,
// as gorge's Effect does once nothing can exile it.

// endMayImprinted is kop.ExtEndMayImprinted: drop the resolving controller's
// while-exiled records over the objects of the resolution's imprinted set.
func (s *State) endMayImprinted() {
	rolled := s.osAnyOf(1 << osRoll)
	if s.g.nimp == 0 && !rolled {
		return
	}
	ctrl := s.res.e.ctrl
	n := 0
	for i := 0; i < int(s.g.nmay); i++ {
		r := *s.mayAt(i)
		if r.dur() == kop.DurPermanent && r.ctrl == ctrl && (s.impHas(r.obj) || rolled && s.rolledBy(r.obj)) {
			continue
		}
		*s.mayAt(n) = r
		n++
	}
	s.g.nmay = uint8(n)
}

// The grant belongs to the permanent that made it and to its player (gorge
// rules resolvingHost, EndImprintedEffects). An Amulet bounced in response to
// its own ability still ends the earlier permission at its next exile; the
// same card back on the battlefield is a new object and doesn't (CR 400.7);
// nor does an exile by the opponent who took control of it ("until YOU
// exile"). The kernel's kept imprinted list is lost with the permanent, so
// each permanent grant an ImpPersist source makes also notes that source in an
// osRoll record, which survives the source's zone changes. Its flag nibble is
// the low half of the source's ver: a card changes zones sixteen times before
// it repeats.

// rollFlag is the osRoll flag nibble of a source at ver.
func rollFlag(ver uint8) uint8 { return ver << 4 }

// rollNote records the permanent play grant over o made by the resolving
// ImpPersist source.
func (s *State) rollNote(k *prep, o Obj) {
	e := &s.res.e
	if k.gen == nil || !k.gen.anySrcMem || int(e.card) >= len(k.t.Cards) || !k.t.Cards[e.card].ImpPersist {
		return
	}
	s.osDrop(func(r *osRec) bool { return r.o == o && r.src == e.obj && r.osKind() == osRoll }) // of an earlier exile of the same card
	s.osAddAt(osRoll|rollFlag(e.srcVer), e.obj, o, s.objs[o].ver)
}

// rolledBy reports whether a grant over o was noted for the resolving
// source, and drops the note when it was.
func (s *State) rolledBy(o Obj) bool {
	e := &s.res.e
	return s.osDrop(func(r *osRec) bool {
		return r.o == o && r.src == e.obj && r.osKind() == osRoll && r.osFlags() == rollFlag(e.srcVer)
	}) > 0
}
