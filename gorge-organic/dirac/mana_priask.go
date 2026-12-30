package dirac

import (
	"math/bits"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// A priority-time activation of a colour-asking unless source (kop.Ability.ManaAskColour
// with ManaUnless: Rhystic Cave's "{T}: Choose a color. Add one mana of that color unless
// any player pays {1}", CR 605.1a) or a reveal-for-mana source (kop.Ability.ManaReveal:
// Rosheen, Roaring Prophet; Metalworker; Sacellum Godspeaker). The first is offered under
// Config.PriorityManaAsk alone. The second is offered in every configuration while its
// controller holds a card to reveal: no plan taps it for a cast other sources already pay,
// so without the option its mana could never raise that cast's {X} (CR 107.3a, 605.3a).
//
// gorge's payment windows never list such a source (CR 605.4: an instant-speed-only
// ability, rules untappedManaSource), and its prefix search ends at the other player's
// unless ask, so the colour ask (askColPause) and the unless walk (castWinUnless*) are
// otherwise reachable only inside a cast's window, which gorge never poses for it. The
// knob makes the activation a priority option instead: the {T} is paid at once, the
// activator answers the colour (ChGenManaChoice), every living player is asked in seat
// order whether to pay {1} (ChGenPayMode, the payer's own mana window and tap-another
// pick as in a cast's window), and the mana is added unless one of them paid; priority
// then returns to the activator, no stack object involved (CR 605.3b).
//
// The frame is ctlManaAsk. It has no build, so it parks in the colour window's own
// fields (genState.winSrc, winUnless, winUnlessSrc, winUnlessPay): the colour is not
// asked while winUnlessColor is 0, the unless walk is live once it is set. For a
// ManaReveal source winUnless and winUnlessPay stay 0, pickF holds the ability index,
// and genState.rem[0:nrem] holds the hand cards picked so far.

// useRevealMana: some card has a reveal-for-mana ability.
var useRevealMana = newGenUse(func(t *kop.Table) bool {
	for i := range t.Cards {
		for j := range t.Cards[i].Abilities {
			if a := &t.Cards[i].Abilities[j]; a.Kind == kop.AbMana && a.ManaReveal {
				return true
			}
		}
	}
	return false
})

// DebugNoRevealOffer offers a reveal-for-mana source's activation nowhere (mutation tests).
var DebugNoRevealOffer bool

// revealManaAbAt returns the ability index of sl's first non-latent ManaReveal
// ability when live, or -1.
func (s *State) revealManaAbAt(k *prep, sl Slot) int {
	if sl == NoSlot || k.gen == nil || !k.gen.uses.has(useRevealMana) || s.genLost(k, sl) {
		return -1
	}
	abs := k.t.Cards[s.cardAt(sl)].Abilities
	for i := range abs {
		if a := &abs[i]; a.Kind == kop.AbMana && a.ManaReveal && a.AFlags&kop.AfLatent == 0 {
			return i
		}
	}
	return -1
}

// hasRevealMana reports whether seat p controls any permanent with a live ManaReveal ability.
func (s *State) hasRevealMana(k *prep, p uint8) bool {
	if k.gen == nil || !k.gen.uses.has(useRevealMana) || DebugNoRevealOffer {
		return false
	}
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		if s.revealManaAbAt(k, m.first()) >= 0 {
			return true
		}
	}
	return false
}

// revealManaAt returns the active ManaReveal ability index for sl during ctlManaAsk, or -1.
func (s *State) revealManaAt(k *prep, sl Slot) int {
	if s.g.winUnless != 0 || s.g.winUnlessPay != 0 || sl == NoSlot {
		return -1
	}
	ai := int(s.g.pickF)
	abs := k.t.Cards[s.cardAt(sl)].Abilities
	if ai < 0 || ai >= len(abs) {
		return -1
	}
	if a := &abs[ai]; a.Kind == kop.AbMana && a.ManaReveal && a.AFlags&kop.AfLatent == 0 {
		return ai
	}
	return -1
}

// revealManaCands adds eligible unpicked hand cards for the ManaReveal ability ab to d.
func (s *State) revealManaCands(k *prep, ab *kop.Ability, p uint8, d *Decision) {
	if len(ab.Prog) == 0 {
		return
	}
	f := ab.Prog[0].F
	pl := &s.pl[p]
	for i := uint8(0); i < pl.handN; i++ {
		o := pl.hand[i]
		picked := false
		for j := uint8(0); j < s.g.nrem; j++ {
			if s.g.rem[j] == o {
				picked = true
				break
			}
		}
		if picked || s.tokenLeftBattlefield(o) {
			continue
		}
		if s.matchCardGen(k, f, s.objs[o].card, p, p, o) {
			d.add(MakeAction(AkChoose, TCode(o), 0, 0))
		}
	}
}

// revealManaAdd adds count * ManaN mana of ab.ManaColors for p (restricted via
// ab.ManaRestrict when nonzero, artifact-tagged when applicable).
func (s *State) revealManaAdd(k *prep, p uint8, sl Slot, ab *kop.Ability, count int) {
	n := count * max(int(ab.ManaN), 1)
	col := bits.TrailingZeros8(uint8(ab.ManaColors))
	if n > 0 && col < kop.NumManaKinds {
		if ab.ManaRestrict != 0 {
			if k.artMana && k.cards[s.cardAt(sl)].manaTyped {
				s.g.poolArt[SeatIx(p)] |= poolArtRestr
			}
			if k.gen == nil || n > 255 || !s.addRestr(k, p, ab.ManaRestrict, col, uint8(n)) {
				s.capFull(StallRestrSrc)
			}
		} else {
			s.poolAdd(p, col, n)
			if k.artMana {
				s.artTagN(k, p, s.cardAt(sl), col, n)
			}
		}
	}
}

// revealManaCount is the number of p's hand cards the ManaReveal ability ab can reveal.
func (s *State) revealManaCount(k *prep, p uint8, ab *kop.Ability) (n int) {
	if len(ab.Prog) == 0 {
		return 0
	}
	pl := &s.pl[p]
	for i := uint8(0); i < pl.handN; i++ {
		if o := pl.hand[i]; !s.tokenLeftBattlefield(o) && s.matchCardGen(k, ab.Prog[0].F, s.objs[o].card, p, p, o) {
			n++
		}
	}
	return n
}

// revealManaMost is the most mana the ManaReveal source at sl makes, every matching card
// revealed, and its colour (gorge revealManaMost).
func (s *State) revealManaMost(k *prep, sl Slot) (n, col uint8) {
	ai := s.revealManaAbAt(k, sl)
	if ai < 0 {
		return 0, 0
	}
	ab := &k.t.Cards[s.cardAt(sl)].Abilities[ai]
	return uint8(min(s.revealManaCount(k, s.perms[sl].ctrl, ab)*max(int(ab.ManaN), 1), 255)), uint8(ab.ManaColors)
}

// addRevealUnits adds to a the ManaReveal sources of p payment d may spend: the one-tap census
// (availForCapped) counts none of them (gorge triggeredCostXReveal).
func (s *State) addRevealUnits(k *prep, p uint8, a *avail, d *payDesc) {
	if !s.hasRevealMana(k, p) {
		return
	}
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		sl := m.first()
		if n, col := s.revealManaMost(k, sl); n != 0 && s.canTapRevealMana(k, sl) && s.revealManaAdmits(k, sl, d) {
			a.addUnits(col, n)
		}
	}
}

// revealManaAdmits reports whether payment d (nil: any) may spend the mana of the
// ManaReveal source at sl (gorge potentialRestrictionAdmits, CR 106.6).
func (s *State) revealManaAdmits(k *prep, sl Slot, d *payDesc) bool {
	ai := s.revealManaAbAt(k, sl)
	if ai < 0 {
		return false
	}
	ab := &k.t.Cards[s.cardAt(sl)].Abilities[ai]
	if d == nil || ab.ManaRestrict == 0 {
		return true
	}
	dx := *d
	if dx.class == pdSpell && int(dx.card) < len(k.cards) {
		dx.xCost = dx.xCost || k.cards[dx.card].cost.X > 0
	}
	return s.restrSrcAdmits(k, s.perms[sl].ctrl, sl, ab, &dx)
}

// DebugRevealRestrGap makes a reveal-for-mana source (Rosheen, Roaring Prophet) a
// restricted scripted gap again, DebugRevealOneCard has a prefix reveal one card, and
// DebugOfferXUnread leaves the {X} of an offered cast's cost unread (mutation tests).
var DebugRevealRestrGap, DebugRevealOneCard, DebugOfferXUnread bool

// dropRevealGaps drops from m each ManaReveal source whose mana is spendable only on
// costs that contain {X} when play a's cost contains none (gorge revealGapUseless).
func (s *State) dropRevealGaps(k *prep, a Action, m slotMask) slotMask {
	for b := m; b.any(); b = b.rest() {
		sl := b.first()
		if ai := s.revealManaAbAt(k, sl); ai >= 0 && !s.playCostHasX(k, a) &&
			s.restrHasCostX(k, k.t.Cards[s.cardAt(sl)].Abilities[ai].ManaRestrict) {
			m = m.without(sl)
		}
	}
	return m
}

// playCostHasX reports whether the cost of play a contains {X}: a cast's by the card's
// mana cost, an activation's by the ability's (gorge playCostHasX).
func (s *State) playCostHasX(k *prep, a Action) bool {
	o := Obj(a.Source())
	if o >= MaxObj {
		return false
	}
	c := s.objs[o].card
	if a.Kind() != AkActivate {
		return k.cards[c].cost.X > 0
	}
	if ob := &s.objs[o]; ob.zone == kop.ZoneBattlefield && ob.slot != NoSlot {
		c = s.cardAt(ob.slot)
	}
	abs := k.t.Cards[c].Abilities
	return int(a.Mode()) < len(abs) && abs[a.Mode()].Cost.Mana.X > 0
}

// revealManaFloat is the activation a prefix search or a payment window makes: every
// matching card revealed, the most mana it makes (gorge scriptAnswers).
func (s *State) revealManaFloat(k *prep, p uint8, sl Slot) {
	if ai := s.revealManaAbAt(k, sl); ai >= 0 {
		ab := &k.t.Cards[s.cardAt(sl)].Abilities[ai]
		n := s.revealManaCount(k, p, ab)
		if DebugRevealOneCard {
			n = min(n, 1)
		}
		s.revealManaAdd(k, p, sl, ab, n)
	}
}

// revealManaFinish completes a ManaReveal activation: adds ManaN * nrem mana of
// ManaColors (restricted via ManaRestrict when nonzero), clears rem, and returns
// priority to the activator.
func (s *State) revealManaFinish(k *prep, sl Slot, ab *kop.Ability) {
	count := int(s.g.nrem)
	s.g.nrem = 0
	s.g.pickF = 0
	s.revealManaAdd(k, s.prio, sl, ab, count)
	s.ctl, s.passes = ctlPriority, 0
}

// priManaAskOn is Config.PriorityManaAsk.
func (s *State) priManaAskOn() bool { return s.g.priAsk&1 != 0 } // seat-ok: a flag, not a seat's bit

// priManaAskAb is the ability index of the unless or reveal-for-mana source at sl
// offered at priority (the unless one under Config.PriorityManaAsk), or -1.
func (s *State) priManaAskAb(k *prep, sl Slot) int {
	if k.gen == nil {
		return -1
	}
	if s.priManaAskOn() && s.askColDeferred(k, sl) && s.askColUnless(k, sl) {
		return int(k.gen.small(s.cardAt(sl)).askAb)
	}
	if !k.gen.uses.has(useRevealMana) || DebugNoRevealOffer {
		return -1
	}
	return s.revealManaAbAt(k, sl)
}

// canTapRevealMana reports whether a ManaReveal permanent at sl can be tapped now.
func (s *State) canTapRevealMana(k *prep, sl Slot) bool {
	p := &s.perms[sl]
	if p.flags&pfTapped != 0 || p.ovr.flags&(ovLoseAll|ovLoseAllEOT) != 0 || s.activationSick(k, sl) {
		return false
	}
	if k.gen != nil && k.gen.anyCantAct && s.actForbiddenAb(k, sl, true, false) {
		return false
	}
	return true
}

// priManaAskOffers adds player p's activations of an untapped unless or
// reveal-for-mana source to the priority options (legal.go activateOffers).
func (s *State) priManaAskOffers(k *prep, d *Decision, p uint8) {
	if !s.priManaAskOn() && !s.hasRevealMana(k, p) {
		return
	}
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		sl := m.first()
		ai := s.priManaAskAb(k, sl)
		if ai < 0 {
			continue
		}
		if s.revealManaAbAt(k, sl) == ai {
			if n, _ := s.revealManaMost(k, sl); n != 0 && s.canTapRevealMana(k, sl) {
				d.add(MakeAction(AkActivate, TCode(s.perms[sl].obj), 0, uint8(ai)))
			}
			continue
		}
		if s.canTapForMana(k, sl) && (!s.askColDeferred(k, sl) || s.askColFeePaid(k, p, sl)) {
			d.add(MakeAction(AkActivate, TCode(s.perms[sl].obj), 0, uint8(ai)))
		}
	}
}

// priManaAskBegin starts the activation a names when it is an unless or
// reveal-for-mana source's. false: not such an activation.
func (s *State) priManaAskBegin(k *prep, a Action) bool {
	if a.Kind() != AkActivate || k.gen == nil || !s.priManaAskOn() && !k.gen.uses.has(useRevealMana) {
		return false
	}
	sl := s.objs[Obj(a.Source())].slot
	if sl == NoSlot || s.priManaAskAb(k, sl) != int(a.Mode()) {
		return false
	}
	s.windowTapCost(k, sl, false)
	if ai := s.revealManaAbAt(k, sl); ai == int(a.Mode()) {
		ab := &k.t.Cards[s.cardAt(sl)].Abilities[ai]
		s.g.winSrc, s.g.winUnless, s.g.winUnlessPay, s.g.pickF, s.g.nrem = sl, 0, 0, uint16(ai), 0
		var probe Decision
		s.revealManaCands(k, ab, s.prio, &probe)
		if probe.N == 0 {
			s.revealManaFinish(k, sl, ab)
			return true
		}
		s.ctl = ctlManaAsk
		return true
	}
	s.g.winSrc, s.g.winUnless, s.g.winUnlessPay = sl, 0, 0
	s.ctl = ctlManaAsk
	return true
}

// priManaAskColour: the frame still waits on the colour answer.
func (s *State) priManaAskColour() bool {
	return s.winUnlessPayer() == 0 && s.winUnlessColor() == 0
}

// priManaAskOptions poses the frame's ask: the activator's reveal pick (for a
// ManaReveal source), or the colour then each payer's pay/decline (unless source).
func (s *State) priManaAskOptions(k *prep, d *Decision) {
	if s.sacPlayAsked(k) {
		s.sacPlayAskOptions(k, d) // mana_sacplay.go
		return
	}
	if ai := s.revealManaAt(k, s.g.winSrc); ai >= 0 {
		ab := &k.t.Cards[s.cardAt(s.g.winSrc)].Abilities[ai]
		d.Kind, d.Sub, d.Player = DkChoose, ChGenReveal, s.prio
		s.revealManaCands(k, ab, s.prio, d)
		d.add(MakeAction(AkDone, 0, 0, 0))
		return
	}
	if s.priManaAskColour() {
		d.Kind, d.Player = DkChoose, s.prio
		askColOptions(d)
		return
	}
	s.castWinUnlessOptions(k, d)
}

// priManaAskPickKeepsOpen reports whether pick a keeps the same ChGenReveal
// decision open (so SeqNo stays unchanged across picks, matching gorge).
func (s *State) priManaAskPickKeepsOpen(k *prep, a Action) bool {
	ai := s.revealManaAt(k, s.g.winSrc)
	if ai < 0 || a.Kind() != AkChoose {
		return false
	}
	ab := &k.t.Cards[s.cardAt(s.g.winSrc)].Abilities[ai]
	var probe Decision
	s.revealManaCands(k, ab, s.prio, &probe)
	// More than 1 remaining candidate means after recording a, at least 1 remains.
	return probe.N > 1
}

// applyPriManaAsk answers the frame's ask.
func (s *State) applyPriManaAsk(k *prep, a Action) {
	if s.sacPlayAsked(k) {
		s.sacPlayMake(k, s.prio, s.g.winSrc, a.Mode()+1) // the colour of a Treasure, or of a Spawn's tap (mana_sacplay.go)
		return
	}
	if ai := s.revealManaAt(k, s.g.winSrc); ai >= 0 {
		sl := s.g.winSrc
		ab := &k.t.Cards[s.cardAt(sl)].Abilities[ai]
		if a.Kind() == AkDone {
			s.revealManaFinish(k, sl, ab)
			return
		}
		if int(s.g.nrem) >= maxRem {
			s.capFull(StallRemember)
			return
		}
		s.g.rem[s.g.nrem] = Obj(a.Source())
		s.g.nrem++
		var probe Decision
		s.revealManaCands(k, ab, s.prio, &probe)
		if probe.N == 0 {
			s.revealManaFinish(k, sl, ab)
		}
		return
	}
	if !s.priManaAskColour() {
		s.applyCastWinUnless(k, a)
		return
	}
	sl, col := s.g.winSrc, int(a.Mode())
	if !s.askColStart(k, s.prio, sl, col) {
		s.g.winUnlessSrc = sl
		s.winUnlessSetColor(uint8(col))
		s.finishManaUnless(k, true) // the fee went unpaid: the activation makes nothing
		return
	}
	s.g.winUnlessSrc = sl
	s.castWinUnlessStart()
	s.winUnlessSetColor(uint8(col))
	if s.winUnlessPayer() == 0 {
		s.finishManaUnless(k, false) // no living payer: the mana is added
	}
}
