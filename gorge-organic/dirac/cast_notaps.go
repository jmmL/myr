package dirac

import (
	"slices"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// A spell that convoke or improvise may pay for, cast with nothing tapped for it (CR 702.51a, 702.126a: "you may").
//
// The searches that find a play's mana before the play leave such a spell to its own window, which activates Phyrexian Tower but
// doesn't wait for what the sacrifice triggers. So Depth Defiler, castable from two Treasures and a creature sacrificed beside
// Skittering Precursor (the Eldrazi Spawn it makes pays the last mana), was no longer offered once Archway of Innovation had given
// it improvise. A seat that is offered every play gets those casts too, and they are made as if the keyword weren't there.

// offerNoTaps, a bit of offerM between the seats' and offerTapAsked, makes hasConvoke and isImprovise answer no: until the
// play is made or taken back (StepInto), or on a fork.
const offerNoTaps = 1 << 5

// DebugNoTapsOffer leaves such casts out (mutation tests).
var DebugNoTapsOffer bool

// noTapsLive: p can sacrifice a permanent for mana that takes another one, or one that taps for mana first and frees the bestowed
// creature it wears (wornTapSacs): the cases the spell's own window prices short.
func (s *State) noTapsLive(k *prep, p uint8) bool {
	return s.offerAll(p) && s.planFees() && s.offerM&(offerTrial|offerNoTaps) == 0 && !DebugNoTapsOffer &&
		k.gen != nil && k.gen.anyConvoke && (s.playKickSacs(k, p).any() || s.wornTapSacs(k, p))
}

// DebugNoWornTapSacs leaves those out of noTapsLive (mutation tests).
var DebugNoWornTapSacs bool

// wornTapSacs: an Eldrazi Spawn of p wears a bestowed creature and can tap for mana by a granted ability (Path of Annihilation) before
// it is sacrificed for {C}. Both come before the cast that needs the freed creature (CR 605.3a, 702.103f).
func (s *State) wornTapSacs(k *prep, p uint8) bool {
	if !k.gen.anyBestow || len(k.gen.grantPC) == 0 || DebugNoWornTapSacs {
		return false
	}
	for m := s.anyFreedHostOf(p, k, false); m.any(); m = m.rest() {
		if sl := m.first(); s.grantTapNow(k, sl) && s.grantMay(k, sl) {
			return true
		}
	}
	return false
}

// tapCastKind: the kinds of play that cast such a spell, for emerge and bestow too.
func tapCastKind(kind ActionKind) bool {
	return kind == AkMayFlash || kind == AkBestow || isCastKind(kind)
}

// castTapPays: a casts a spell of p that permanents may be tapped for.
func (s *State) castTapPays(k *prep, p uint8, a Action) bool {
	if !tapCastKind(a.Kind()) {
		return false
	}
	o := Obj(a.Source())
	return s.tapPays(k, p, s.objs[o].card, o, s.objs[o].zone == kop.ZoneHand)
}

// tapSpellHeld: p has a card that such a cast may be made of, in hand, in the graveyard or played by a permission from exile (Party
// Thrasher gives those convoke).
func (s *State) tapSpellHeld(k *prep, p uint8) bool {
	pays := func(o Obj) bool {
		return !k.cards[s.objs[o].card].land && s.castTapPays(k, p, MakeAction(AkCast, TCode(o), 0, 0))
	}
	pl := &s.pl[p]
	if slices.ContainsFunc(pl.hand[:pl.handN], pays) || slices.ContainsFunc(pl.grave[:pl.graveN], pays) {
		return true
	}
	for i := range int(s.g.nmay) {
		if o := s.mayAt(i).obj; s.objs[o].zone == kop.ZoneExile && pays(o) {
			return true
		}
	}
	return false
}

// hasCastLike: d lists a, or for a card in exile any cast of it (the permission is part of the action).
func (s *State) hasCastLike(d *Decision, a Action) bool {
	o := Obj(a.Source())
	return hasOption(d, a) || s.objs[o].zone == kop.ZoneExile && slices.ContainsFunc(d.Options[:d.N], func(b Action) bool {
		return isCastKind(b.Kind()) && Obj(b.Source()) == o
	})
}

// sacTriggerPays: after p sacrifices the permanent at c to the source at sl, before any play, what that triggers resolves and then such
// a spell, missing from d, is castable with both the new permanents and the taps (CR 605.3a, 117.4).
func (s *State) sacTriggerPays(k *prep, d *Decision, p uint8, sl, c Slot) bool {
	if !s.noTapsLive(k, p) || !s.tapSpellHeld(k, p) {
		return false
	}
	w := trialStates.Get().(*State)
	defer trialStates.Put(w)
	w.CopyFrom(s)
	w.sacFloat(k, p, sl, c)
	if w.npend == 0 && w.sp == s.sp {
		return false
	}
	w.resolvePrefixStack(k, s.sp, true)
	if w.over || w.ctl != ctlPriority || w.prio != p || w.g.stalled != 0 {
		return false
	}
	var after Decision
	w.offerM |= offerTrial
	w.priorityOptions(k, &after)
	w.offerM &^= offerTrial
	w.screenAdded(k, &after, p)
	return slices.ContainsFunc(after.Options[:after.N], func(a Action) bool {
		return isCastKind(a.Kind()) && s.castTapPays(k, p, a) && !s.hasCastLike(d, a)
	})
}

// noTapsOffers adds to p's menu d the casts of such spells that only this way completes.
func (s *State) noTapsOffers(k *prep, d *Decision, p uint8) {
	if !s.noTapsLive(k, p) || !s.tapSpellHeld(k, p) {
		return
	}
	bare, w := trialStates.Get().(*State), trialStates.Get().(*State)
	bare.CopyFrom(s)
	bare.offerM |= offerNoTaps | offerTrial
	var menu Decision
	bare.priorityOptions(k, &menu)
	bare.offerM &^= offerTrial
	for _, a := range menu.Options[:menu.N] {
		if tapCastKind(a.Kind()) && !hasOption(d, a) && s.castTapPays(k, p, a) && bare.finishes(&w, a, p) {
			d.add(a)
		}
	}
	trialStates.Put(w)
	trialStates.Put(bare)
}

// noTapsCast arms offerNoTaps for play a when nothing else completes it. While it is armed the activations that pay for a come
// through here too, and leave it as it is.
func (s *State) noTapsCast(k *prep, a Action) {
	p := s.prio
	if a.Kind() == AkPass || !s.noTapsLive(k, p) || !s.castTapPays(k, p, a) {
		return
	}
	w := trialStates.Get().(*State)
	if !s.finishes(&w, a, p) {
		s.offerM |= offerNoTaps
		if !s.finishes(&w, a, p) {
			s.offerM &^= offerNoTaps
		}
	}
	trialStates.Put(w)
}
