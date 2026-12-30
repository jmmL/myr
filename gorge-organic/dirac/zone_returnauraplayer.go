package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// returnAuraPlayer is returnAura for an Enchant:Player Aura card (Shadow of
// the Second Sun returned by Phelia, Exuberant Shepherd's end-step trigger):
// CR 303.4f, the player putting it onto the battlefield (its owner, who
// controls it) chooses a player it can enchant, and it enters attached to
// that player; with none it stays where it is (CR 303.4g). gorge asks the
// "enchant" choice only among two or more seats (the dig's own
// Enchant:Player election, digAuraPlayerPark); the answer (answerDigEnchPlayer)
// reruns this with the seat in preAsk.val. It reports whether the ask is
// posed.
func (s *State) returnAuraPlayer(k *prep, o Obj, ctrl uint8) bool {
	c := s.objs[o].card
	seat := uint8(0)
	if p := &s.g.pre; p.obj == o && p.kind == akEnchant && p.state == preDigEnchPlayerDone {
		seat = uint8(p.val)
		*p = preAsk{}
	} else {
		var buf [MaxOptions]uint8
		switch s.playerEnchCands(k, c, ctrl, &buf) {
		case 0:
			return false // CR 303.4g: it stays in its zone
		case 1:
			seat = buf[0]
		default:
			if k.gen == nil || !s.res.active || s.g.pre.state != 0 || s.res.ask != raNone {
				seat = buf[0]
				break
			}
			s.g.pre = preAsk{obj: o, kind: akEnchant, state: preDigEnchPlayer}
			s.res.ask, s.res.askP = raGenRetChoice, ctrl
			s.touch(o)
			return true
		}
	}
	from := s.detach(o)
	if k.gen != nil && k.gen.anyMayLimit {
		s.countMayPlayLand(k, o, from)
	}
	var sl Slot
	if from == kop.ZoneGraveyard {
		sl = s.enterFromGrave(k, o, ctrl, false)
	} else {
		sl = s.enter(k, o, ctrl, false, from)
	}
	s.attachPlayer(k, sl, seat) // CR 303.4f
	return false
}

// linkRetAuraPlayer returns an Enchant:Player Aura card o an until-leaves
// exile held (Shadow of the Second Sun under a sacrificed Static Prison):
// with two or more seats it can enchant, a resolution parks the owner's seat
// ask with the card still in exile (preReturn, kind akEnchant; the answer
// enters it attached to the chosen player) and true is returned; with one it
// enters attached to that seat; with none it stays in exile (CR 303.4f/g).
func (s *State) linkRetAuraPlayer(k *prep, srcCtrl uint8, src, o Obj) bool {
	x := &s.objs[o]
	var buf [MaxOptions]uint8
	n := s.playerEnchCands(k, x.card, x.owner(), &buf)
	if n == 0 {
		return false
	}
	if n > 1 && s.res.active && s.g.pre.state == 0 {
		s.g.pre = preAsk{obj: o, kind: akEnchant, state: preReturn}
		if k.gen.anyLinkCtr {
			s.linkRetStall(k, srcCtrl, src, o)
		}
		return true
	}
	from := s.detach(o)
	nsl := s.enterLinkRetRun(k, o, x.owner(), from)
	s.attachPlayer(k, nsl, buf[0])
	return false
}
