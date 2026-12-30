package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// exileTurnUpExwExt is ExtExileTurnUpExw: SetState TurnFaceUp over Defined$
// ExiledWith (The Creation of Avacyn). gorge's effSetState turns each
// face-down card in exile among the source's exiled-with cards face up
// (setStateExileTurnUp, events.ExileTurnFaceUp); its fold clears FaceDown
// and keeps the ExiledWith link and the looker. The kernel clears the face
// bits of each such osExw record and keeps the record (zone_exilefacedown.go).
//
//kmanifest:ext ExtExileTurnUpExw
func (s *State) exileTurnUpExwExt(_ *prep, _ *kop.Instr) (ok, done bool) {
	e := &s.res.e
	r := s.cold.objSets
	for i := range r {
		if r[i].kind == 0 {
			break
		}
		rec := &r[i]
		if rec.osKind() != osExw || rec.kind&exwFace == 0 || s.objs[rec.o].zone != kop.ZoneExile {
			continue
		}
		if s.exwHas(rec.o, e.obj, e.kind == seTrigger, e.srcVer) {
			rec.kind &^= exwFace | exwLook1
		}
	}
	return true, true
}

// exwInExile is the MayGuardMoveExw guard: some card in exile is exiled with the
// resolving source. The whole set gets one question (CR 607.3: "the exiled card"
// names every card the ability exiled). The Creation of Avacyn's set holds several
// when chapter I has triggered again, a lore counter having been removed and put
// back (CR 714.2b): its player puts all the permanent cards onto the battlefield or
// none, and what didn't go there goes to hand (gorge exiledCardsConfirm).
func (s *State) exwInExile() bool {
	e := &s.res.e
	r := s.cold.objSets
	for i := range r {
		if r[i].kind == 0 {
			break
		}
		rec := &r[i]
		if rec.osKind() == osExw && s.objs[rec.o].zone == kop.ZoneExile && s.exwHas(rec.o, e.obj, e.kind == seTrigger, e.srcVer) {
			return true
		}
	}
	return false
}
