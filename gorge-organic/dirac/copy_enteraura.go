package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// An as-enters copy of an Aura (Estrid's Invocation, Copy Enchantment). The
// copy is entering as an Aura that was not cast as one, so its controller
// chooses what it enchants as it enters (CR 303.4f; no target, so hexproof and
// shroud don't matter). gorge asks that "enchant" choice right after the copy
// election, with the entrant still on the stack or in its zone
// (engine/rules/aura_entry.go): only among two or more legal hosts. With one
// it is attached unasked; with none a resolving spell enters unattached and
// state-based actions put it into the graveyard, and any other entrant stays
// where it is (CR 303.4g).
//
// The election rides the template's second pre-entry ask
// (copy_templatechoice.go): s.g.pre.ask2 is akEnchant and val2 the host's slot,
// or the seat for an Enchant:Player Aura.

// DebugCloneAuraOff enters every copy of an Aura unattached (the mutation test).
var DebugCloneAuraOff bool

// cloneAuraState is what cloneAuraAsk found.
type cloneAuraState uint8

const (
	cloneAuraNone  cloneAuraState = iota // no copied Aura, or its host is settled
	cloneAuraAsked                       // the "enchant" ask is posed
	cloneAuraStays                       // nothing it can enchant (CR 303.4g)
)

// cloneAuraAsk settles what the elected copy in s.g.pre.val enchants as the
// entrant enters under ctrl.
//
//go:noinline
func (s *State) cloneAuraAsk(k *prep, ctrl uint8) cloneAuraState {
	p := &s.g.pre
	if DebugCloneAuraOff || k.gen == nil || Obj(p.val) == NoObj {
		return cloneAuraNone
	}
	c, _, ok := s.cloneTmplCard(Obj(p.val))
	if !ok || k.cards[c].types&kop.TAura == 0 {
		return cloneAuraNone
	}
	if p.ask2 != 0 || s.enterChoiceKind(k, c) != 0 {
		s.capFull(StallCopyAllAsk) // a copied Aura with an as-enters choice of its own
		return cloneAuraNone
	}
	n := 0
	switch k.t.Cards[c].Enchant.Kind {
	case kop.TgtPlayer:
		var seats [MaxOptions]uint8
		n = s.playerEnchCands(k, c, ctrl, &seats)
		p.val2 = seats[0]
	case kop.TgtObject:
		var hosts [MaxOptions]TCode
		if n = s.cloneAuraHosts(k, c, ctrl, &hosts); n != 0 {
			p.val2 = uint8(s.objs[hosts[0]].slot)
		}
	}
	if n == 0 {
		return cloneAuraStays
	}
	p.ask2 = akEnchant
	if n == 1 {
		return cloneAuraNone
	}
	p.kind = akEnchant
	return cloneAuraAsked
}

// cloneAuraHosts is enchantCands for the copied Aura c. One that a resolving spell becomes is
// still that spell, cast this turn: a permanent with protection from spells or from permanents
// cast this turn (Emrakul, the World Anew) can't be chosen (CR 303.4f, 702.16c). One that
// returns to the battlefield is neither.
func (s *State) cloneAuraHosts(k *prep, c CardID, ctrl uint8, out *[MaxOptions]TCode) int {
	if o := s.g.pre.obj; o == NoObj || s.objs[o].zone != kop.ZoneStack {
		return s.enchantCands(k, c, ctrl, out)
	}
	sv := s.g.probe
	s.g.probe = probe{kind: probeSpell, src: NoSlot, card: c, ctrl: ctrl}
	n := s.enchantCands(k, c, ctrl, out)
	s.g.probe = sv
	return n
}

// cloneAuraOptions fills the "enchant" ask.
func (s *State) cloneAuraOptions(k *prep, d *Decision) {
	d.Sub = ChGenEnchant
	c, ctrl := s.preAskCard(), s.cloneEntryCtrl()
	if k.t.Cards[c].Enchant.Kind == kop.TgtPlayer {
		var seats [MaxOptions]uint8
		for _, p := range seats[:s.playerEnchCands(k, c, ctrl, &seats)] {
			d.add(MakeAction(AkChoose, PlayerCode(p), 0, 0))
		}
		return
	}
	var hosts [MaxOptions]TCode
	for _, h := range hosts[:s.cloneAuraHosts(k, c, ctrl, &hosts)] {
		d.add(MakeAction(AkChoose, h, 0, 0))
	}
}

// cloneAuraAnswer records the host the "enchant" ask named.
func (s *State) cloneAuraAnswer(k *prep, a Action) {
	p := &s.g.pre
	if k.t.Cards[s.preAskCard()].Enchant.Kind == kop.TgtPlayer {
		p.val2 = CodeSeat(a.Source())
	} else {
		p.val2 = uint8(s.objs[a.Source()].slot)
	}
}

// cloneAuraAttach attaches the copied Aura that entered at sl to its settled
// host, before its enters check looks (CR 303.4f: it enters attached). It
// reports the host for the Attached triggers, which gorge queues after the
// enters triggers.
//
//go:noinline
func (s *State) cloneAuraAttach(k *prep, sl Slot) Slot {
	p := &s.g.pre
	if p.ask2 != akEnchant || p.obj != s.perms[sl].obj || s.perms[sl].ovr.flags&ovCopy == 0 {
		return NoSlot
	}
	p.ask2 = 0
	if k.t.Cards[s.cardAt(sl)].Enchant.Kind == kop.TgtPlayer {
		s.attachPlayer(k, sl, p.val2)
		return NoSlot
	}
	s.enterOnto(Slot(p.val2))
	return s.attachEntering(k, sl)
}

// cloneAuraStay ends the return of an entrant that elected an Aura with nothing
// to enchant: the card stays in its zone (CR 303.4g) and the program goes on.
func (s *State) cloneAuraStay(k *prep) {
	link := s.g.pre.link
	if !link {
		switch s.prog(k)[s.res.pc].Op {
		case kop.OpReturn, kop.OpReturnEx:
		default:
			s.capFull(StallCopyAllAsk) // a searched or dug card stays with the rest of its zone's cards
			return
		}
		s.g.retMiss = true
	}
	s.g.pre = preAsk{}
	s.res.ask = raNone
	if link {
		if s.resumeReturns(k) {
			return
		}
	} else if s.eachReturnResume(k) {
		return
	}
	s.continueRes(k, 0)
}
