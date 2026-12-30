package dirac

import (
	"math/bits"
	"slices"
	"sync"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// PlayAllConfig is PlayConfig with Config.OfferAll for every seat: the play
// surface that also lists the plays gorge's payment planner never prices and
// its option list therefore carries only while mana floats. The play surface
// has no action that taps a land for mana, so on PlayConfig such a play is
// never available: an escape cast (Phlage, Titan of Fire's Fury), a retrace
// cast (Six's grant), an ability an Equipment or a static grants (Fishing Pole,
// Fledgling Dragon), an {X} activation with a hybrid pip (Fiend Artisan).
// TestOfferCover measures what is still withheld (exp 249).
func PlayAllConfig() Config {
	cfg := PlayConfig()
	cfg.OfferAll = 1<<MaxSeats - 1
	if DebugSolver {
		cfg.Solver = cfg.OfferAll
	}
	if DebugSacMana {
		cfg.SacMana = cfg.OfferAll
	}
	if DebugSacTreasure {
		cfg.SacTreasure = cfg.OfferAll
	}
	return cfg
}

// OffersAll reports whether seat p is offered every play (Config.OfferAll).
func (s *State) OffersAll(p uint8) bool { return s.offerAll(p) }

// offerAll reports whether seat p is offered every play (Config.OfferAll).
func (s *State) offerAll(p uint8) bool { return s.offerM>>p&1 != 0 }

// unpricedOn is Config.GorgeUnpriced for seat p: OfferAll turns it off.
func (s *State) unpricedOn(p uint8) bool { return s.cfg&cfgGorgeUnpriced != 0 && !s.offerAll(p) }

// grantedPays is the OfferAll gate of a granted or gained activation of the
// permanent at sl: the pool pays its mana, or the untapped sources do. A
// source whose cost taps it makes no mana for that cost: an Eldrazi Spawn
// under Fishing Pole sacrifices itself for the {1} and is then not there to
// tap (CR 602.2b). A snow cost keeps the pool gate, as a printed one does
// (activateOffers).
func (s *State) grantedPays(k *prep, p uint8, sl Slot, a *kop.Ability) bool {
	if s.poolPaysAct(k, p, &a.Cost.Mana, payDesc{class: pdAct, card: s.cardAt(sl), src: sl}) {
		return true
	}
	if a.Cost.Mana.Snow != 0 {
		return false
	}
	if a.Cost.Flags&kop.CostTap == 0 {
		return true // canActivate prices it
	}
	s.pcMemoHold()             // an unmarked in-place write (mana_pcmemo.go)
	held := s.ctrlM[SeatIx(p)] // availFor reads ctrlM
	s.ctrlM[SeatIx(p)].clr(sl)
	var av avail
	s.availFor(k, p, &av)
	s.ctrlM[SeatIx(p)] = held
	s.pcMemoRelease()
	return av.affords(&a.Cost.Mana, pipMaskOf(&a.Cost.Mana), 0)
}

// offerTrial marks a fork that a play is tried on, in the bit of offerM past
// the seats: nothing it poses is tried in turn.
const offerTrial = 1 << 7

// offerTapAsked marks such a fork once its line has been asked for convoke or
// improvise taps.
const offerTapAsked = 1 << 6

var trialStates = sync.Pool{New: func() any { return new(State) }}

// screenAdded takes out of d the plays that OfferAll adds to PlayConfig's menu
// and that no payment of the engine completes. The offer's count can price one
// permanent twice: a Solar Transformer as mana and as an improvise tap, a
// Three Tree Mascot as mana and as its own filter, a creature a mana source
// sacrifices for its cost and the play for its own. The pool-only surfaces
// reach such a play only with its mana floating. Each added play is started on
// a fork with a few plain answers, and stays when one of them completes it. So
// does an activation whose target depends on X (targetsByX), which the plain
// menu lists too, and any play while the painful lands could take the last life:
// the payment then keeps that life and the play is taken back.
func (s *State) screenAdded(k *prep, d *Decision, p uint8) {
	last := k.painMana && !DebugOfferLastLife && int(s.pl[SeatIx(p)].life) <= s.painOpen(k, p)
	s.screenOffers(k, d, p, func(a Action) bool {
		if s.targetsByX(k, a) {
			return true
		}
		nodes := lastLifeNodes
		return last && !s.someAnswers(a, p, s.undos, &nodes)
	})
}

// lastLifeNodes bounds someAnswers' search for one play: the plays seen have at most six questions of a few answers.
const lastLifeNodes = 60

// someAnswers reports whether a, a play or an answer of p's, can be followed by answers that complete the play (undos counts the
// plays taken back before it). It tries them all, where finishes tries a few: Fiend Artisan's {B/G}{B/G} from Swamp and Forest is
// one {B} and one {G}. A search that nodes ends says yes.
func (s *State) someAnswers(a Action, p uint8, undos uint8, nodes *int) (ok bool) {
	if *nodes--; *nodes < 0 {
		return true
	}
	w := trialStates.Get().(*State)
	defer func() {
		if recover() != nil {
			ok = true // (and w, left half way through a step, is dropped)
			return
		}
		trialStates.Put(w)
	}()
	w.CopyFrom(s)
	w.offerM |= offerTrial
	w.cfg |= cfgNoElide
	w.Apply(a)
	if w.undos != undos {
		return false
	}
	var d Decision
	w.StepInto(&d)
	if d.Kind == DkNone || d.Kind == DkPriority || d.Player != p {
		return w.undos == undos && w.g.stalled == 0
	}
	return slices.ContainsFunc(d.Options[:d.N], func(b Action) bool { return w.someAnswers(b, p, undos, nodes) })
}

// DebugOfferLastLife is the mutation switch: a play only the player's last life would pay for stays on the menu.
var DebugOfferLastLife bool

// screenOffers takes out of d the plays that the recorded games' menu lacks, or that
// try names, and that no payment completes.
func (s *State) screenOffers(k *prep, d *Decision, p uint8, try func(Action) bool) {
	if s.offerM&offerTrial != 0 || !slices.ContainsFunc(d.Options[:d.N], func(a Action) bool { return a.Kind() != AkPlayLand }) {
		return
	}
	w := trialStates.Get().(*State)
	w.CopyFrom(s)
	w.offerM = 0
	w.SetPlanFees(false) // nor what the narrow menu adds (screenNarrow)
	var plain Decision
	w.priorityOptions(k, &plain)
	n := uint16(0)
	for _, a := range d.Options[:d.N] {
		if a.Kind() != AkPlayLand && (!slices.Contains(plain.Options[:plain.N], a) || try(a)) && !s.finishes(&w, a, p) {
			continue
		}
		d.Options[n] = a
		n++
	}
	d.N = n
	trialStates.Put(w)
}

// screenNarrow is screenAdded for a seat without Config.OfferAll where bots and
// people play (Config.PlanFees): of the plays such a menu lists beyond the
// recorded games' one, and of the kinds narrowAdded names, only those a payment
// completes stay. One permanent can count twice in the offer's census, a granted
// ability can count for more mana than the payment takes from it (menuPays), and an
// activation can have no target for any X the player can pay (CR 602.2b, 601.2c).
func (s *State) screenNarrow(k *prep, d *Decision, p uint8) {
	s.screenOffers(k, d, p, func(a Action) bool { return s.narrowAdded(k, p, a) })
}

// narrowAdded reports whether a is of a kind Config.PlanFees adds to the narrow
// menu: an escape or retrace cast, a cast under the colourless-mana conversion, a
// granted activation, one whose target X decides, or a cast from outside the
// hand that creatures or artifacts may be tapped for (kw_convokefit.go).
func (s *State) narrowAdded(k *prep, p uint8, a Action) bool {
	switch a.Kind() {
	case AkActivate:
		return a.Mode()&0x80 != 0 || s.targetsByX(k, a)
	case AkCast:
		o := Obj(a.Source())
		ob := &s.objs[o]
		if ob.zone == kop.ZoneGraveyard {
			tgt := uint8(a.Target()) // code-ok: the cast's target byte, a mark, no object
			return tgt == retraceTgt || a.Mode() == 2 && tgt == castEvokeTgt || escapeCast(k, ob.card, a.Mode(), tgt)
		}
		return ob.zone == kop.ZoneExile && s.mayConvC(k, p, o) || ob.zone != kop.ZoneHand && s.tapPays(k, p, ob.card, o, false)
	}
	return false
}

// xTargetBuild reports whether the build under way is such an activation.
func (s *State) xTargetBuild() bool {
	if !s.buildLive() || s.bld().e.kind != seAbility || s.bld().e.obj == NoObj {
		return false
	}
	k := s.k()
	abs := k.t.Cards[s.bld().e.card].Abilities
	ab := int(s.bld().e.ab)
	return ab < len(abs) && targetByX(k, &abs[ab])
}

// targetsByX reports whether a activates an ability with an X in its cost whose
// target X decides (Chthonian Nightmare: a creature card with mana value X).
// The menu lists it on a target for no X in particular, and with no target for
// an X the player can pay it can't be activated (CR 602.2b, 601.2c).
func (s *State) targetsByX(k *prep, a Action) bool {
	sl := s.objs[Obj(a.Source())].slot
	if a.Kind() != AkActivate || sl == NoSlot || DebugOfferNoXTarget {
		return false
	}
	abs := k.t.Cards[s.cardAt(sl)].Abilities
	if int(a.Mode()) >= len(abs) {
		return false
	}
	return targetByX(k, &abs[a.Mode()])
}

// targetByX reports whether ab has an X in its cost that decides a target.
func targetByX(k *prep, ab *kop.Ability) bool {
	if !ab.Cost.EnergyX && ab.Cost.Mana.X == 0 {
		return false
	}
	return slices.ContainsFunc(ab.Targets[:ab.NTargets], func(t kop.TargetSpec) bool {
		return k.t.Filters[t.Filter].PredV.K == kop.VX
	})
}

// DebugOfferNoXTarget is the mutation switch: such an activation stays on the
// menu whatever X can target.
var DebugOfferNoXTarget bool

// DebugXActivationPoolOnly is the mutation switch: a narrow menu lists an activation with {X} that gorge's planner declines (Fiend
// Artisan's {X}{B/G}) only when the floating mana pays it.
var DebugXActivationPoolOnly bool

// dropDeadEnds takes the answers (modes, values of X, colours, taps, sacrifices, targets that set the price) that no
// further answer completes out of the question d of a play under way (an {X}
// an Eldrazi Spawn would have to pay as mana and as the sacrifice). When none
// completes the question stands as it is, and the play is reversed.
func (s *State) dropDeadEnds(d *Decision) {
	if s.offerM&offerTrial != 0 || d.N < 2 || d.Kind != DkChoose && d.Kind != DkModes && d.Kind != DkTarget {
		return
	}
	if s.sacCostAsked() {
		return // sacCostKeep has done so
	}
	if d.Kind == DkTarget {
		// lands that wait for the target haven't shown what they pay for (tgtLateMana)
		b := s.bld()
		if !b.xLate || b.e.kind != seSpell || !s.spellTgtDep(s.k(), b.e.ctrl, b.e.card, b.e.obj) {
			return
		}
	} else if !s.offerAll(d.Player) && !s.xTargetBuild() && !(d.Sub == ChX && s.planFees()) && !s.escalatesFromSources() && s.bld().bfl&bflPipsFirst == 0 {
		return
	}
	w := trialStates.Get().(*State)
	var keep Decision
	for _, a := range d.Options[:d.N] {
		if s.finishes(&w, a, d.Player) {
			keep.add(a)
		}
	}
	if keep.N > 0 {
		d.N = uint16(copy(d.Options[:], keep.Options[:keep.N]))
	}
	trialStates.Put(w)
}

// picksFit has tryLine announce the taps tapFitBuild finds (kw_convokefit.go).
const picksFit = 254

// tapsNoMana and tapsNoColour are runLine's picks that announce every tap of a
// permanent that makes no mana itself, or none coloured, and leave the other
// sources to pay: an Eldrazi Spawn between two creatures, a Sky Diamond between two
// artifacts.
const (
	tapsNoMana   = -1
	tapsNoColour = -2
)

// finishes reports whether one of a few ways to go on from the answer a
// completes p's play. Each is played on the fork *w.
func (s *State) finishes(w **State, a Action, p uint8) bool {
	lines := []int{picksFit, 255, 0, 1, 2, 3, 4, tapsSpared, tapsNoMana, tapsNoColour} // the taps announced: a split that pays, all, none, a few, improviseRest's, then two kinds
	if k := s.k(); k.gen == nil || !k.gen.anyConvoke {
		lines = lines[1:7]
	} else if s.offerAll(p) && !DebugNoEmergeFit {
		for i := range emergeFitMax {
			lines = append(lines, emergeFit0+i)
		}
	}
	if (*w).pool == nil {
		(*w).pool = new(ForkPool)
	}
	freed := &(*w).pool.freed // these lines share what they learn, nothing else does
	freed.n, freed.on = 0, true
	defer func() { freed.on = false }()
	tapped := false
	// the taps are announced, or none was offered, and the creature is still to be chosen
	sacLeft := s.ctl == ctlBuild && s.bld().cas == casEmergeWait && s.bld().stage != bsCasualty
	for _, picks := range lines {
		if !tapped && (picks < 0 || picks >= emergeFit0 && !sacLeft) {
			continue // nothing to tap
		}
		for last := 0; last < 2; last++ { // the other questions: their first answer, or their last
			ok, asked, crashed := s.tryLine(*w, a, p, picks, last)
			if ok {
				return true
			}
			tapped = tapped || (*w).offerM&offerTapAsked != 0
			if crashed {
				*w = new(State) // left half way through a step
			}
			if !asked {
				return false // nothing to answer: every line is this one
			}
		}
	}
	return false
}

// emergeFit0+i is the line that sacrifices the i-th kind of creature for an emerge cast and announces a split that pays what is left
// of the cost with it gone, or once the taps are made only sacrifices it: the others fit the whole emerge cost, of which that creature pays its mana value (CR 601.2f, 702.119a).
const (
	emergeFit0   = 300
	emergeFitMax = 8
)

// DebugNoEmergeFit leaves those lines out (mutation tests only).
var DebugNoEmergeFit bool

// tapsSpared is the line that announces the artifacts improviseRest finds.
const tapsSpared = -3

// wantedTap is the answer of a line with picks tapsNoMana or tapsNoColour to the
// tap question d: the first (last 1: the last) tap such a line announces, else Done.
func (s *State) wantedTap(d *Decision, picks, last int) Action {
	k := s.k()
	b := d.Options[0]
	for _, x := range d.Options[:d.N] {
		if x.Kind() == AkDone {
			if b.Kind() == AkDone || !s.tapWanted(k, b, picks) {
				b = x
			}
		} else if s.tapWanted(k, x, picks) {
			b = x
			if last == 0 {
				break
			}
		}
	}
	return b
}

// tapWanted reports whether such a line announces the tap x.
func (s *State) tapWanted(k *prep, x Action, picks int) bool {
	sl := s.objs[Obj(x.Source())].slot
	pc := s.manaPCGen(k, sl)
	if pc.manaAb < 0 || pc.manaTap && s.activationSick(k, sl) {
		return true // it makes no mana now
	}
	return picks == tapsNoColour && s.srcMaskAt(pc, sl)&0x1f == 0
}

// tryLine plays a on w and answers what follows until the play is complete:
// the next priority, another player's question or the end of the game. No
// decision is elided, so nothing resolves and no hidden card is read. asked
// reports a question with a choice.
func (s *State) tryLine(w *State, a Action, p uint8, picks, last int) (ok, asked, crashed bool) {
	defer func() {
		if recover() != nil {
			ok, crashed = false, true
		}
	}()
	w.CopyFrom(s)
	w.offerM |= offerTrial
	w.cfg |= cfgNoElide
	undos := w.undos
	w.Apply(a)
	ok, asked = w.runLine(p, picks, last, undos)
	if ok && s.ctl == ctlBuild && w.ctl == ctlOver {
		ok = !w.diedUnpaid(p, s.pipLifeSaid(w))
	}
	return ok, asked, false
}

// diedUnpaid: the game ended while p made mana for the play under way, and what floats doesn't pay for it: the play could never have
// been completed (CR 601.2h).
func (w *State) diedUnpaid(p uint8, pips int) bool {
	made := poolTotal(&w.pl[SeatIx(p)])
	if made == 0 || w.bld().bfl&bflPushed == 0 || w.pl[SeatIx(p)].life > 0 {
		return false
	}
	if !DebugPipLifeUnpaid && int(w.pl[SeatIx(p)].life)+pips > 0 {
		return false // the life its pips took ended the game, and that is paid once the mana is (CR 601.2h)
	}
	c := xFolded(w.buildCost(w.k()), int(w.bld().e.x))
	return made < unitsOwed(&c)
}

// pipLifeSaid is the life that the pips announced on w take, a copy of s on which the play under way in s went on. The cost is read
// from s: w's game is over.
func (s *State) pipLifeSaid(w *State) int {
	k := s.k()
	b, n := w.bld(), 0
	defer s.payTableDone(k)
	k = s.payTable(k, s.buildPaysLifeForBlack(k)) // (with his {B} so written)
	switch {
	case s.hybLifeBuild(k):
		for i := range b.pipN {
			if b.pipCol(i) == phyrexianLife {
				n++
			}
		}
	case s.phyBuild(k):
		n = bits.OnesCount8(b.pipC[0] & uint8(1<<min(b.pipN, 8)-1))
	}
	return 2 * n
}

// DebugPipLifeUnpaid takes such a play for one never paid (mutation tests).
var DebugPipLifeUnpaid bool

// linesMixed, for a line's last: each question's first option, but the hybrid pips after the first their last ({U}{G} for {G/U}{G/U}).
const linesMixed = 2

// runLine answers p's questions with the first option of each (last 1: the last) until the play that is under way is complete:
// ok, or taken back (undos is the count of those before it).
func (w *State) runLine(p uint8, picks, last int, undos uint8) (ok, asked bool) {
	var d Decision
	var rest slotMask
	taps, pips := 0, 0
	var fit tapFitPlan
	sac, sacked := NoObj, false // the creature that an emergeFit0 line gives, and whether it was
	for i := 0; i < 80 && w.undos == undos; i++ {
		w.StepInto(&d)
		if d.Kind == DkNone || d.Kind == DkPriority || d.Player != p {
			return w.undos == undos && w.g.stalled == 0, asked
		}
		asked = asked || d.N > 1
		b := d.Options[min(last, 1)*int(d.N-1)]
		if last == linesMixed {
			b = d.Options[0]
			if d.Kind == DkChoose && d.Sub == ChGenPip {
				if pips > 0 {
					b = d.Options[d.N-1]
				}
				pips++
			}
		}
		if w.sacCostAsked() && !DebugSacCostTwoTries {
			b = d.Options[0] // what makes no mana by being sacrificed, then each candidate in turn (sacCostOrder)
			if picks > 0 && picks < int(d.N) {
				b = d.Options[picks]
			}
		}
		if d.Kind == DkChoose && d.Sub == ChCostSacrifice && picks >= emergeFit0 && !sacked {
			if sac != NoObj {
				b = MakeAction(AkChoose, TCode(sac), 0, 0)
			} else if i := picks - emergeFit0; i < int(d.N) {
				b = d.Options[i] // no tap was asked for
			} else {
				return false, false // the last line
			}
			if !slices.Contains(d.Options[:d.N], b) {
				return false, true
			}
			sacked = true
			w.Apply(b)
			continue
		}
		if d.Kind == DkChoose && d.Sub == ChGenConvoke {
			w.offerM |= offerTapAsked
			if picks == picksFit || picks >= emergeFit0 {
				if taps == 0 {
					k := w.k()
					if picks == picksFit {
						fit, _ = w.tapFitBuild(k, w.convokeCost(k), slotMask{})
					} else if sac, fit, ok = w.emergeFit(k, picks-emergeFit0); !ok {
						return false, sac != NoObj // no such creature: the last line
					}
				}
				for _, x := range d.Options[:d.N] {
					if x.Kind() == AkDone {
						b = x // none left to announce
					}
				}
				if taps < fit.n {
					b = MakeAction(AkChoose, TCode(fit.pick[taps].o), 0, fit.pick[taps].mode)
					if !slices.Contains(d.Options[:d.N], b) {
						return false, true
					}
				}
				taps++
				w.Apply(b)
				continue
			}
			if picks == tapsSpared {
				if taps == 0 {
					rest = w.improviseRest(w.k())
				}
				b = d.Options[0]
				for _, x := range d.Options[:d.N] {
					if x.Kind() == AkDone && !rest.any() || x.Kind() != AkDone && rest.has(w.objs[Obj(x.Source())].slot) {
						b = x
						break
					}
				}
				if b.Kind() != AkDone {
					rest = rest.without(w.objs[Obj(b.Source())].slot)
				}
				taps++
				w.Apply(b)
				continue
			}
			if picks < 0 {
				b = w.wantedTap(&d, picks, last)
				w.Apply(b)
				continue
			}
			// Done sorts before the taps
			for _, x := range d.Options[:d.N] {
				if done := x.Kind() == AkDone; done == (taps >= picks) {
					b = x
					if last == 0 {
						break
					}
				}
			}
			taps++
		}
		w.Apply(b)
	}
	return false, asked
}

// unitsOwed is the mana units cost takes with {X} at 0.
func unitsOwed(cost *kop.ManaCost) int {
	n := int(cost.Generic) + hybN(cost)
	for _, p := range cost.Pips {
		n += int(p)
	}
	return n
}

// MenuWithPool fills d with the menu the deciding player p would see at this
// decision with its lands tapped and pool floating (W U B R G C), on the fork
// w: what the rules allow once that mana is there, targets and additional costs
// included. The play-surface census reads it (organic census_test.go).
func (s *State) MenuWithPool(w *State, p uint8, pool [kop.NumManaKinds]uint8, d *Decision) {
	w.CopyFrom(s)
	k := w.k()
	for m := w.ctrlM[p]; m.any(); m = m.rest() {
		if sl := m.first(); k.t.Cards[w.cardAt(sl)].Types&kop.TLand != 0 {
			w.perms[sl].flags |= pfTapped
			w.touchSl(sl)
		}
	}
	w.pl[p].pool = pool
	w.StepInto(d)
}
