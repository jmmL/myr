package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Casting a card as its Adventure, or prototyped, by a way of casting other
// than the ordinary one from hand: through a permission or with retrace (CR
// 715.3, 718.3: the player chooses as they cast the card, wherever from; gorge
// engine/rules/face_route.go).
//
// The action is the base cast's AkCast with castFace set and the face in the
// target byte, as Mosswood Dreadknight's Adventure-only permission already is
// (cast_adventuregrant.go). The base cast's own offer is made with the object
// showing the face, so its price, riders, targets and timing are the face's,
// and beginCast then builds the base cast with the face turned up.

// StallFaceRoute: the face is castable here for an alternative cost of the
// permission's, a cast whose target byte is taken. The game stalls loudly
// rather than leave it out.
const StallFaceRoute = 168

func init() { stallNames[StallFaceRoute] = "faceroute" }

// DebugFaceRouteOff leaves out every face cast this file offers (mutation
// testing only: the lockstep must catch it).
var DebugFaceRouteOff bool

// castRouteFace is the face of card c that any way of casting it may choose: an
// Adventure or a prototype.
func castRouteFace(k *prep, c CardID) (CardID, bool) {
	cd := &k.t.Cards[c]
	if cd.FaceMode != kop.FaceAdventure && cd.FaceMode != kop.FacePrototype || cd.Face != 0 || len(cd.Faces) != 2 || DebugFaceRouteOff {
		return 0, false
	}
	return cd.Faces[1], true
}

// showCastFace makes o show castRouteFace for the length of an offer; ok is
// false, and nothing changes, for a card with none and for a land's Adventure,
// which gorge's permission walks don't reach. hideCastFace ends it.
func (s *State) showCastFace(k *prep, o Obj) (was CardID, ok bool) {
	if k.gen == nil || !k.gen.anyFaces {
		return 0, false
	}
	ob := &s.objs[o]
	f, ok := castRouteFace(k, ob.card)
	if !ok || k.cards[ob.card].land {
		return 0, false
	}
	was, ob.card = ob.card, f // a probe: no touch, put back by hideCastFace
	return was, true
}

// hideCastFace puts o's card back and makes the casts of it that d holds from n0
// on casts of the face. A granted emerge of the face is left out: the action
// would be the front's own emerge cast, already offered, and gorge offers a
// prototyped emerge cast from hand alone (offerEmergeFace).
func (s *State) hideCastFace(d *Decision, o Obj, was CardID, n0 uint16) {
	s.objs[o].card = was
	n := n0
	for i := n0; i < d.N; i++ {
		if a := d.Options[i]; a.Kind() != AkMayFlash || a.Source() != TCode(o) {
			d.Options[n] = a
			n++
		}
	}
	d.N = n
	for i := n0; i < d.N; i++ {
		if a := d.Options[i]; a.Kind() == AkCast && a.Source() == TCode(o) {
			d.Options[i] = MakeAction(AkCast, TCode(o), 1, a.Mode()|castFace) // code-ok: the face's index
		}
	}
}

// offerPermittedFace offers the other face of a card that p's permissions to cast
// from its zone reach. A permission must cover the face being cast (CR 715.3a):
// "creature spells" names no Adventure sorcery. A hand card's (Omniscience) is not
// offered: gorge delivers those as alternative costs, which it does not extend to
// another face.
func (s *State) offerPermittedFace(k *prep, d *Decision, p uint8, o Obj, sorc bool, av *avail) {
	was, ok := s.showCastFace(k, o)
	if !ok {
		return
	}
	n0 := d.N
	if fr, fl := s.mayPlayParts(k, p, o); fr.grant {
		mode := castMayPlay
		if fr.free {
			mode |= castFree
		}
		s.offerPlay(k, d, p, o, mode, sorc, false, fr.anyMana, false, s.mayPlayUnpriced(k, p, o, fr.anyMana, av), av)
	} else if fl > 0 {
		s.capFull(StallFaceRoute)
	}
	s.hideCastFace(d, o, was, n0)
}

// offerRetraceFace offers the retrace cast of graveyard card o as its other
// face. A grant of the keyword must cover that face (CR 601.3e): Six's "nonland
// permanent cards" has no sorcery. Its discard is owed on top of the face's cost
// (CR 702.81a).
func (s *State) offerRetraceFace(k *prep, d *Decision, p uint8, o Obj, sorc bool) {
	c := s.objs[o].card
	f, ok := castRouteFace(k, c)
	if !ok {
		return
	}
	rc := &k.t.Cards[c].RetraceCost
	if !k.t.Cards[c].Retrace {
		s.objs[o].card = f // a probe: no touch, put back below
		ab := s.retraceGrant(k, o)
		s.objs[o].card = c
		if ab == nil {
			return
		}
		rc = &ab.Cost
	}
	if graveLossOn(k) && s.graveRetraceHidden(k, o, k.t.Cards[c].Retrace) || rc.Flags == 0 || !s.pickCostPayable(k, p, rc, o) {
		return
	}
	if retraceGrantBarred(k, f) {
		s.capFull(StallFaceRoute)
		return
	}
	if !s.faceCastable(k, p, o, f, sorc) {
		return
	}
	if s.cfg&(cfgGorgeAutopay|cfgGorgeLowering) != 0 && !s.offerAll(p) && s.g.availX&availWalk == 0 {
		// gorge plans no retrace cast: the floating pool pays it (offerRetraceCasts)
		was, _ := s.showCastFace(k, o)
		pays := s.FeatPoolPays(p, o, 2|8)
		s.objs[o].card = was
		if !pays {
			return
		}
	}
	d.add(MakeAction(AkCast, TCode(o), 1, 2|castFace)) // code-ok: the face's index
}

// mayPlayRiderCost is cost under the riders of the permission p casts o through.
func (s *State) mayPlayRiderCost(k *prep, p uint8, o Obj, cost kop.ManaCost) kop.ManaCost {
	if s.g.mayPlayAny || s.mayPlayAnyType(k, p, o) {
		return anyTypePips(cost)
	}
	return planUnderRider(cost, false, s.mayPlayIgnoreColor(k, p, o))
}
