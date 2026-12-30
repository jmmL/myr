package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// The Adventure or the prototyped cast of a card an effect has a player cast as
// it resolves (cascade, discover, Amped Raptor, Crabomination; gorge
// engine/rules/play_face.go, engine/effects/play_face.go).
//
// The player chooses as they cast the card (CR 715.3, 718.3), and only the
// chosen spell decides whether the cast is legal (CR 715.3a, 718.3a). The effect
// offers the card once; as its cast begins, before the card is on the stack, the
// player is asked which spell it is when both can be cast (build.faceAsk), and
// the cast is the only one otherwise. A Play of a copy (CopyCard$) and a Play
// that can play the card's land front are left at the card as it is, in both
// engines.

// DebugPlayFaceOff leaves out every face this file offers (mutation testing
// only: the lockstep must catch it).
var DebugPlayFaceOff bool

// freeFace is the other face an effect's cast of o may choose.
func (s *State) freeFace(k *prep, o Obj) (CardID, bool) {
	if k.gen == nil || !k.gen.anyFaces || DebugPlayFaceOff {
		return 0, false
	}
	return castRouteFace(k, s.objs[o].card)
}

// freeFaceOK reports whether the Play in allows p's cast of o as its other face
// and p could make it now. in nil is a Play with no filter on the spell.
func (s *State) freeFaceOK(k *prep, in *kop.Instr, p uint8, o Obj) bool {
	f, ok := s.freeFace(k, o)
	return ok && s.freeFaceAllowed(k, in, p, o, f) && s.freeFaceLegal(k, p, o, f)
}

// freeFaceLegal: p could cast o as its face f now, its cost aside (CR 601.2c,
// 601.3).
func (s *State) freeFaceLegal(k *prep, p uint8, o Obj, f CardID) bool {
	ob := &s.objs[o]
	was := ob.card
	ob.card = f // a probe: no touch, put back below
	ok := s.spellTargetsFeasibleFrom(k, f, p, o) && !(k.gen.anyCantCast && s.castForbiddenFree(k, p, f, o))
	ob.card = was
	return ok
}

// freeFaceAllowed: the Play in lets o be cast as f. Its filter names cards, which
// the front decides (CR 715.4), but a bound on the spell's mana value reads the
// spell (freeSpellMV; cascade and discover, CR 702.85a, 701.57a).
func (s *State) freeFaceAllowed(k *prep, in *kop.Instr, p uint8, o Obj, f CardID) bool {
	if in == nil {
		return true
	}
	zone := kop.Zone(in.C & 7)
	ob := &s.objs[o]
	if in.C&64 != 0 || k.cards[ob.card].land && in.C&freeLands != 0 {
		return false
	}
	if castFreeFilterOn(in, zone) {
		if land := k.cards[ob.card].land; in.C&freeSpellMV == 0 || land && !s.matchCardGenAt(k, in.F, ob.card, ob.owner(), p, o, nil) {
			return s.matchCardGenAt(k, in.F, ob.card, ob.owner(), p, o, nil)
		}
		cx := s.ctxCur()
		cx.spellMV = true
		was := ob.card
		ob.card = f
		ok := s.matchCardGenAt(k, in.F, f, ob.owner(), p, o, &cx)
		ob.card = was
		if !ok {
			return false
		}
	}
	if s.res.pc == 0 {
		return true
	}
	switch d := &s.prog(k)[s.res.pc-1]; {
	case d.Op != kop.OpDiscover:
		return true
	case d.C == 2:
		return payLifeOwed(k, f) < s.cascadeMV(k)
	default:
		return payLifeOwed(k, f) <= s.value(k, d.A)
	}
}

// noteFreeWays records with the queue, as o is picked, that the Play's own filter
// allows o only as its other face or only as the card it is.
func (s *State) noteFreeWays(k *prep, o Obj) {
	f, ok := s.freeFace(k, o)
	if !ok {
		return
	}
	in := &s.prog(k)[s.res.pc]
	if in.Op != kop.OpCastFree {
		return // a hideaway's play: any
	}
	var note seatWord
	p, ob := s.res.e.ctrl, &s.objs[o]
	if !s.freeFaceAllowed(k, in, p, o, f) {
		note = freeOnlyFront
	} else if k.cards[ob.card].land {
		note = freeOnlyFace
	} else if zone := kop.Zone(in.C & 7); castFreeFilterOn(in, zone) {
		cx := s.ctxCur()
		cx.spellMV = in.C&freeSpellMV != 0
		if !s.matchCardGenAt(k, in.F, ob.card, ob.owner(), p, o, &cx) {
			note = freeOnlyFace
		}
	}
	for _, q := range s.g.freeQ[:s.g.nfq] {
		if _, ok := s.freeFace(k, q); ok && s.g.freeP&(freeOnlyFace|freeOnlyFront) != note {
			s.capFull(StallFaceRoute) // the queue has one note for every card in it
			return
		}
	}
	s.g.freeP = s.g.freeP&^(freeOnlyFace|freeOnlyFront) | note
}

// freeWays reports how ctrl can cast the queued card o now: as the card it is, as
// its other face. One the Play's alternative cost can't be paid for doesn't
// count (gorge's beginPlay declines it).
func (s *State) freeWays(k *prep, o Obj, ctrl uint8) (front, face bool) {
	c := s.objs[o].card
	front = (s.spellTargetsFeasibleFrom(k, c, ctrl, o) || s.playKickedOnly(k, o, ctrl, s.g.freeP)) && s.freeCostPayable(k, c, ctrl)
	f, ok := s.freeFace(k, o)
	if !ok || s.g.freeP&freeOnlyFront != 0 {
		return front, false
	}
	front = front && s.g.freeP&freeOnlyFace == 0 && !k.cards[c].land && !(k.gen.anyCantCast && s.castForbiddenFree(k, ctrl, c, o))
	return front, s.freeFaceLegal(k, ctrl, o, f) && s.freeCostPayable(k, f, ctrl)
}

// freeCostPayable: ctrl can pay what the queue's Play charges for a spell c in
// place of its mana cost (cast_freeenergy.go, cast_freediscard.go).
func (s *State) freeCostPayable(k *prep, c CardID, ctrl uint8) bool {
	return !(s.g.freeP&freeEnergyMV != 0 && payLifeOwed(k, c) > int(s.g.energy[ctrl]) ||
		s.g.freeP&freeDiscard != 0 && s.pl[ctrl].handN == 0)
}

// beginFreeCast begins ctrl's cast of the queued card o, as its other face when
// face is set.
//
// freePaid without freeCopy is a Play without WithoutManaCost$ True (Vaan, Street
// Thief's dug card, Chandra Acolyte's targeted graveyard card): gorge's beginPlay
// begins the ordinary cast paying its printed cost (CR 601.2, alternative timing).
// Mid-resolution no payment plan exists (gorge plans offers only), so the cast is
// lowered: the manual CR 601.2g window pays what the pool does not, and a cost
// neither can cover reverses the cast (CR 733.1), the card back in its zone and
// still remembered (the forget only commits with the cast). gorge's target ask
// gates an unpayable paid cast before its menu (CR 601.2c, 733.1), and the window
// reverses one it cannot cover; both read s.g.freeP&freePaid at the cast flow's
// target stage (cast.go bsTargets, playTargetAborts).
func (s *State) beginFreeCast(k *prep, o Obj, ctrl uint8, face bool) {
	mode, tgt := castFree, uint8(0)
	if s.g.freeP&(freePaid|freeEnergyMV) == freePaid {
		mode = 0
	}
	if face {
		s.turnFaceCast(k, o, 1)
		mode, tgt = mode|castFace, 1
	}
	holder := s.prio
	s.prio = ctrl // the caster (beginCast reads it)
	s.beginCast(k, o, mode, tgt)
	s.prio = holder
	if mode&castFree == 0 {
		s.bld().bfl |= bflLowered // no plan: the window pays (cast_exilegrant.go's copy does the same)
	}
	if s.g.freeP&freeEnergyMV != 0 {
		s.bld().payEnergy = uint8(payLifeOwed(k, s.objs[o].card)) // the mana value (cast_mayplaypaylife.go)
	}
	s.bld().kickAsk = !face // kw_kickplay.go
}

// playFaceOptions asks which spell the card being cast is: mode 0 the card as it
// is, 1 its other face. The flag is cleared at the answer: a search copies the
// position and poses the ask again.
func (s *State) playFaceOptions(d *Decision) {
	d.Kind, d.Sub, d.Player = DkChoose, ChMultikick, s.bld().e.ctrl
	d.add(MakeAction(AkChoose, 0, 0, 0))
	d.add(MakeAction(AkChoose, 0, 0, 1))
}

// answerPlayFace settles playFaceOptions. The build has pushed nothing yet, so
// the other face's simply takes its place.
func (s *State) answerPlayFace(k *prep, n uint8) {
	s.bld().faceAsk = false
	if e := s.bld().e; n != 0 {
		s.beginFreeCast(k, e.obj, e.ctrl, true)
	}
}

// FeatPlayFaceAsk reports whether the pending ask is playFaceOptions', and names
// the card and its other face.
func (s *State) FeatPlayFaceAsk() (front, face CardID, ok bool) {
	if !s.buildLive() || !s.bld().faceAsk {
		return 0, 0, false
	}
	front = s.bld().e.card
	face, ok = castRouteFace(s.k(), front)
	return front, face, ok
}
