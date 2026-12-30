package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// "You may play it" over an exiled modal double-faced card: the player chooses
// either face (CR 712.9), so the back land is played too (Unstable Amulet
// exiling Pinnacle Monk; gorge mayPlayModalLandIds). A play-from-zone static
// (Crucible of Worlds) gives it too, priorityMayBackLand.

// mayTurnBackLand marks a permission record that gives the back land:
// mayPlay.turn's bit 25 (beside mayTurnConvC).
const mayTurnBackLand mayWord = 1 << 25

// DebugMayBackLandOff is the mutation switch: no permission gives a back land.
var DebugMayBackLandOff bool

// backLandMark is the mark of a record OpMayPlay in makes over card o in zone:
// none for a grant that names nonland cards. A grant whose filter F names the
// cards it admits gives the back land when that face is one of them (CR 712.11b):
// "cards you own exiled this way" (Wheel of Potential) is, a creature card isn't.
func (s *State) backLandMark(k *prep, in *kop.Instr, zone kop.Zone, ctrl uint8, o Obj) mayWord {
	if zone != kop.ZoneExile && zone != kop.ZoneGraveyard || in.B.N&(kop.MayPlayNonLand|kop.MayPlayInstSorc|kop.MayPlayAdventure) != 0 || DebugMayBackLandOff {
		return 0
	}
	if in.F != 0 && in.A.N != kop.DurWhileValid { // a DurWhileValid grant's F is what its controller must control
		cd := &k.t.Cards[s.objs[o].card]
		if cd.FaceMode != kop.FaceModal || cd.Face != 0 || len(cd.Faces) != 2 || !s.matchCardGenAt(k, in.F, cd.Faces[1], s.objs[o].owner(), ctrl, o, nil) {
			return 0
		}
	}
	return mayTurnBackLand
}

// offerMayBackLand offers the back land of record r's card.
func (s *State) offerMayBackLand(k *prep, d *Decision, r mayPlay, landOK bool) {
	if !landOK || r.turn&mayTurnBackLand == 0 || !k.gen.anyFaces {
		return
	}
	if z := s.objs[r.obj].zone; z == kop.ZoneExile || z == kop.ZoneGraveyard {
		s.addMayBackLand(k, d, r.obj)
	}
}

// addMayBackLand offers o's back land once, however many permissions allow it.
func (s *State) addMayBackLand(k *prep, d *Decision, o Obj) {
	n := d.N
	s.offerFaceLand(k, d, o)
	if d.N == n {
		return
	}
	for i := 0; i < int(n); i++ {
		if d.Options[i] == d.Options[n] {
			d.N = n // two permissions over one card are one play
			return
		}
	}
}

// priorityMayBackLand offers the back lands a play-from-zone static allows,
// the face turned up while the static judges it (CR 712.11b).
func (s *State) priorityMayBackLand(k *prep, d *Decision, p uint8) {
	s.eachMayBack(k, p, func(o Obj) {
		cd := &k.t.Cards[s.objs[o].card]
		if cd.FaceMode != kop.FaceModal || cd.Face != 0 || len(cd.Faces) != 2 || !k.cards[cd.Faces[1]].land || DebugMayBackLandOff {
			return
		}
		ob := &s.objs[o]
		was := ob.card
		ob.card = cd.Faces[1] // the probe: no touch, restored below
		rest, life := s.mayPlayParts(k, p, o)
		raise, _, _ := s.mayRaise(k, p, o)
		ob.card = was
		// a pay-life permission (Bolas's Citadel) still plays a land; one
		// with an extra cost can't, a land play having no cost to add it to
		if (rest.grant || life > 0) && raise == nil {
			s.addMayBackLand(k, d, o)
		}
	})
}

// eachMayBack visits every card a permission could play from outside the
// hand: all graveyards and exiles, and p's library top under a library grant.
func (s *State) eachMayBack(k *prep, p uint8, try func(Obj)) {
	for pp := uint8(0); pp < s.nSeats(); pp++ {
		if s.out(pp) {
			continue
		}
		q := &s.pl[pp]
		for i := 0; i < int(q.graveN); i++ {
			try(q.grave[i])
		}
		for i := 0; i < int(q.exileN); i++ {
			try(q.exile[i])
		}
	}
	if s.mayPlayZones(k, p)&(1<<kop.ZoneLibrary) != 0 {
		s.tryLibTop(p, try)
	}
}
