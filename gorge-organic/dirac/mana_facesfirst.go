package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// DebugFacesAfterMana is the mutation: the mana of a hybrid cast is tapped before its colours are announced, for every seat.
var DebugFacesAfterMana bool

// facesFirst reports whether the spell p begins to cast has its lands tapped after its hybrid pips are announced (CR 601.2b, then
// 601.2g), and notes it for tapAnnouncedFaces. The lockstep taps them as the cast begins, as the oracle has to in gorge: the plan
// guesses each pip's colour, and an announcement of the other one taps a second land and leaves the first one's mana floating. A
// Swamp and a Forest then both pay for one {B/G}. The seats that answer for themselves (Config.OfferAll) and a person's
// (Config.KeepBest) announce first, and the plan taps for the colours they named.
//
// These keep the old order: a {2/W} or a Phyrexian pip, an {X}, a price that depends on the target, a cost other permanents help to
// pay, and a board with a filter land that one of the colours needs: the plan for the named colours can't use its paid ability.
//
//go:noinline
func (s *State) facesFirst(k *prep, p uint8) bool {
	b := s.bld()
	e := &b.e
	if DebugFacesAfterMana || !s.offerAll(p) && !s.keepBestOn(p) || b.altAdd != 0 || e.flags&(sfAnyMana|sfFree) != 0 || b.bfl&bflAnyColor != 0 {
		return false
	}
	cost := s.buildCost(k)
	b.facesDue = cost.Hyb[0] != 0 && cost.Hyb[0] != kop.HybTwobrid && !cost.Phyrexian() && cost.X == 0 &&
		!s.spellTgtDep(k, p, e.card, e.obj) && !s.contribPays(k, p, e.card, e.obj, true) && (k.gen == nil || !s.gapMask(k, p, gfFilt).any() || s.everyFacePays(k, p, &cost))
	return b.facesDue
}

// everyFacePays reports whether p's sources pay the hybrid cost whichever colours are named, a filter land making only its {C} or the
// like: Forest, Hidden Grotto and an Eldrazi Spawn that Path of Annihilation lets tap for any colour pay Strength of the Harvest's
// {2}{G/W} either way, and the Spawn is still there to be enchanted.
func (s *State) everyFacePays(k *prep, p uint8, cost *kop.ManaCost) bool {
	if DebugFacesNoFilter {
		return false
	}
	var av avail
	s.availFor(k, p, &av)
	n, f := hybFacesOf(cost)
	for m := range 1 << n {
		if r := f.resolve(*cost, n, hybWitnessMask(m, n)); !av.affords(&r, pipMaskOf(&r), 0) {
			return false
		}
	}
	return true
}

// DebugFacesNoFilter is the mutation switch: a filter land on the board keeps the old order for every hybrid cast.
var DebugFacesNoFilter bool

// tapAnnouncedFaces taps for a cast whose lands waited for its colours (facesFirst), once they are all named and before the targets:
// a permanent the payment sacrifices is then no target, as in the lockstep's order, unless nothing else is one (mana_xfirst.go). A cost no plan pays is left to the window.
func (s *State) tapAnnouncedFaces(k *prep) {
	b := s.bld()
	b.facesDue = false
	p := b.e.ctrl
	cost := s.buildCost(k)
	if s.loweredPoolPays(k, &b.e, cost, false) || s.plainTargetFirst(k) && s.lowerTakesTarget(k) {
		return
	}
	var av avail
	s.availFor(k, p, &av)
	if cost.Hyb[0] == 0 && av.affords(&cost, pipMaskOf(&cost), 0) {
		if b.manaNP == 0 && b.bfl&bflPushed != 0 {
			b.manaNP = 1 + s.npend // the payment's mana abilities queue from here (unpushSpell keeps them)
		}
		s.lowerWitnessEx(k, p, NoObj)
	}
}
