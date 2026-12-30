package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// A play permission over a modal double-faced card also lets its nonland back
// face be cast (CR 712.11b: the player chooses the face as they cast it; only
// that face is judged, CR 601.3e): gorge mayPlayModalSpellWalk. The cast is a
// face cast (castFace, target = face 1) through the permission (castMayPlay).

// mayTurnBackSpell marks a permission record that gives the nonland back face:
// mayPlay.turn's bit 26. A grant restricted to some kind of card gets no mark:
// the record judged the front face only, so the back face is withheld.
const mayTurnBackSpell mayWord = 1 << 26

// backSpellMark is the mark of a record OpMayPlay in makes over a card in zone.
func backSpellMark(in *kop.Instr, zone kop.Zone) mayWord {
	if zone != kop.ZoneExile && zone != kop.ZoneGraveyard || in.B.N&(kop.MayPlayInstSorc|kop.MayPlayAdventure) != 0 || in.F != 0 {
		return 0
	}
	return mayTurnBackSpell
}

// DebugMayBackSpellOff is the mutation switch: no permission casts a back face.
var DebugMayBackSpellOff bool

// modalSpellBackDef is object o's nonland back face, ok false if o isn't a
// front-up modal card with one.
func (s *State) modalSpellBackDef(k *prep, o Obj) (CardID, bool) {
	cd := &k.t.Cards[s.objs[o].card]
	if cd.FaceMode != kop.FaceModal || cd.Face != 0 || len(cd.Faces) != 2 || k.cards[cd.Faces[1]].land || DebugMayBackSpellOff {
		return 0, false
	}
	return cd.Faces[1], true
}

// addMayBackSpell offers casting o's back face once, however many permissions
// allow it.
func (s *State) addMayBackSpell(d *Decision, o Obj, free bool) {
	mode := castFace | castMayPlay
	if free {
		mode |= castFree
	}
	a := MakeAction(AkCast, TCode(o), 1, mode)
	for i := 0; i < int(d.N); i++ {
		if d.Options[i] == a {
			return
		}
	}
	d.add(a)
}

// offerMayBackSpell offers the back face of record r's card.
func (s *State) offerMayBackSpell(k *prep, d *Decision, p uint8, r mayPlay, sorc bool) {
	if !k.gen.anyFaces || r.turn&mayTurnBackSpell == 0 || r.payLife() {
		return
	}
	z := s.objs[r.obj].zone
	if z != kop.ZoneExile && z != kop.ZoneGraveyard && z != kop.ZoneLibrary {
		return
	}
	c, ok := s.modalSpellBackDef(k, r.obj)
	if !ok {
		return
	}
	free := r.kind&kop.MayPlayFree != 0
	anyMana := r.kind&kop.MayPlayAnyType != 0
	anyColor := r.kind&kop.MayPlayIgnoreColor != 0 && !anyMana
	if s.faceCastableUnder(k, p, r.obj, c, sorc, free, anyMana, anyColor) {
		s.addMayBackSpell(d, r.obj, free)
	}
}

// priorityMayBackSpell offers the back faces a play-from-zone static allows,
// the face turned up while the static judges it. A once-per-turn permission
// (Muldrotha) is not covered, as in gorge.
func (s *State) priorityMayBackSpell(k *prep, d *Decision, p uint8, sorc bool) {
	s.eachMayBack(k, p, func(o Obj) {
		c, ok := s.modalSpellBackDef(k, o)
		if !ok {
			return
		}
		ob := &s.objs[o]
		was := ob.card
		ob.card = c // the probe: no touch, restored below
		if raise, _, _ := s.mayRaise(k, p, o); raise != nil {
			ob.card = was
			return // a permission with an extra cost is not covered, as in gorge
		}
		grant, free, anyMana := false, false, false
		s.mayPlayStatics(k, p, o, func(st statSrc) bool {
			fl := st.a.Static.StFlags
			if fl&(kop.StMayPayLife|kop.StOncePerTurn|kop.StRemove6Counters) != 0 {
				return true
			}
			grant = grant || fl&kop.StFreeOnly == 0
			free = free || fl&kop.StWithoutManaCost != 0
			anyMana = anyMana || fl&kop.StAnyManaType != 0
			return true
		})
		ob.card = was
		if grant && s.faceCastableUnder(k, p, o, c, sorc, free, anyMana, false) {
			s.addMayBackSpell(d, o, free)
		}
	})
}
