package dirac

import (
	"math/bits"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// Phyrexian Tower at priority: "{T}, Sacrifice a creature: Add {B}{B}" as a play of its own.
//
// A payment makes no sacrifice it can do without (mana_sacask.go). But some costs can be paid in more than one amount: an {X}, a
// {B} that 2 life may pay, a dearer either-or part, a repeated kicker. The least amount never needs the sacrifice, so its mana
// would never reach the greater ones. A seat that is offered every play (Config.OfferAll) gets the ability itself: the player
// picks the creature, {B}{B} floats, and the spell is the next choice (CR 605.3a).
//
// It is offered only when some such play then has more ways to be paid: the creature is gone and the mana lasts one step. That is
// tried on a fork.

// sacSoloAct: a activates such an ability by itself.
func (s *State) sacSoloAct(k *prep, a Action) bool {
	if a.Kind() != AkActivate {
		return false
	}
	sl := s.objs[Obj(a.Source())].slot
	return sl != NoSlot && s.sacSoloAb(k, sl) == int(a.Mode())
}

// sacSoloAb is the index of the ability at sl, -1 for none: a sacrifice that makes mana of one kind, spent on anything.
func (s *State) sacSoloAb(k *prep, sl Slot) int {
	c := s.cardAt(sl)
	if !k.sacXOf(c) {
		return -1
	}
	ab := k.tapXAbOf(c)
	if ab.ManaRestrict != 0 || kop.SacReflManaAb(ab) || kop.SacXAnyColour(ab) {
		return -1
	}
	return int(k.tapXAb[c])
}

// sacSoloDo sacrifices the permanent chosen; the mana floats and the player keeps priority (CR 117.3c).
func (s *State) sacSoloDo(k *prep) {
	r := s.sacRec()
	p, sl, vic := s.prio, s.objs[Obj(r.act.Source())].slot, s.objs[r.picks[0]].slot
	r.mode = sacOff
	s.sacFloat(k, p, sl, vic)
	s.ctl, s.passes = ctlPriority, 0
}

func (s *State) sacFloat(k *prep, p uint8, sl, vic Slot) {
	s.filtMemoReset()
	s.clearPlanSacWitness()
	s.tapXDo(k, p, tapXStep{kind: tapXAct, sl: sl, cand: vic, cand2: NoSlot})
}

// sacManaOffers adds the activations p may make to d, whose first n options are the plays listed already.
func (s *State) sacManaOffers(k *prep, d *Decision, p uint8, n int) {
	if s.sacRec() == nil || s.offerM&offerTrial != 0 || DebugNoSacAsk {
		return
	}
	srcs := s.feeSacs(k, p)
	if !srcs.any() {
		return
	}
	for m := srcs; m.any(); m = m.rest() {
		sl := m.first()
		if s.g.solveM != 0 && s.solverPays(p) {
			if ab := s.sacSoloAb(k, sl); ab >= 0 && s.soloHelps(k, d.Options[:n], p, sl) {
				d.add(MakeAction(AkActivate, TCode(s.perms[sl].obj), 0, uint8(ab)))
			}
			continue
		}
		if ab := s.sacSoloAb(k, sl); ab >= 0 && (s.sacSoloHelps(k, d.Options[:n], p, sl) || s.sacSoloPays(k, d, p, sl) || s.sacSoloFrees(k, d.Options[:n], p, sl) || s.sacSoloSpares(k, d.Options[:n], p, sl)) {
			d.add(MakeAction(AkActivate, TCode(s.perms[sl].obj), 0, uint8(ab)))
		}
	}
}

// sacSoloHelps: with one of the creatures sacrificed to the source at sl, some play in opts has more ways to be paid.
func (s *State) sacSoloHelps(k *prep, opts []Action, p uint8, sl Slot) bool {
	var cs [MaxPerm]Slot
	var w *State
	nc := s.tapXCands(k, p, sl, &cs)
	pips := false
	for _, a := range opts {
		if !s.sacFlexible(k, a) {
			continue
		}
		have, inMana := s.sacWays(a, p, false), 0
		if pips = s.sacPipsLife(k, a); pips {
			inMana = s.sacWays(a, p, true)
		}
		for i, c := range cs[:nc] {
			if i > 0 && s.sameToken(c, cs[i-1]) {
				continue
			}
			if w == nil {
				w = new(State)
			}
			w.CopyFrom(s)
			w.sacFloat(k, p, sl, c)
			if w.g.stalled == 0 && w.win < 0 && (w.sacWays(a, p, false) > have || pips && w.sacWays(a, p, true) > inMana) {
				return true
			}
		}
	}
	return false
}

// sacSoloPays: with one of the creatures sacrificed to the source at sl and its triggers resolved, a spell that taps help pay for and
// that isn't in d can be cast (cast_notaps.go).
func (s *State) sacSoloPays(k *prep, d *Decision, p uint8, sl Slot) bool {
	var cs [MaxPerm]Slot
	for _, c := range cs[:s.tapXCands(k, p, sl, &cs)] {
		if s.sacTriggerPays(k, d, p, sl, c) {
			return true
		}
	}
	return false
}

// sacFlexible: the cost of play a comes in more than one amount.
func (s *State) sacFlexible(k *prep, a Action) bool {
	o := Obj(a.Source())
	if a.Kind() == AkPass || a.Kind() == AkPlayLand {
		return false
	}
	c := s.objs[o].card
	cd := &k.t.Cards[c]
	if a.Kind() == AkActivate {
		if int(a.Mode()) >= len(cd.Abilities) {
			return false
		}
		m := &cd.Abilities[a.Mode()].Cost.Mana
		return m.X != 0 || s.lifePaysPips(k, m)
	}
	return cd.Cost.X != 0 || cd.HasAltAdd || cd.HasMultikicker || cd.HasModeCost || s.lifePaysPips(k, &cd.Cost)
}

// sacPipsLife: life may pay for some pip of play a's cost.
func (s *State) sacPipsLife(k *prep, a Action) bool {
	cd := &k.t.Cards[s.objs[Obj(a.Source())].card]
	c := &cd.Cost
	if a.Kind() == AkActivate {
		c = &cd.Abilities[a.Mode()].Cost.Mana
	}
	return !DebugSacWaysLifeOnly && s.lifePaysPips(k, c)
}

// lifePaysPips: the player to act may pay life for some pip of c. K'rrik's table (payTable) has {B} written so already.
func (s *State) lifePaysPips(k *prep, c *kop.ManaCost) bool {
	return c.Phyrexian() || c.BlackLife() && s.offerAll(s.prio) || costHasBlack(c) && s.paysLifeForBlack(k, s.prio)
}

// costHasBlack: a pip of c is black, or black and another colour.
func costHasBlack(c *kop.ManaCost) bool {
	if c.Pips[kop.B] != 0 {
		return true
	}
	if c.Hyb[0] == kop.HybTwobrid {
		return false
	}
	n, f := hybFacesOf(c)
	for i := range n {
		if f[i][0] == kop.B || f[i][1] == kop.B {
			return true
		}
	}
	return false
}

// DebugSacWaysLifeOnly counts the ways to pay such a cost along the line that pays life for each pip only (mutation tests).
var DebugSacWaysLifeOnly bool

// sacWays counts the answers p has to the questions of play a that set its cost, answering each with the last and going on. With
// mana each pip that life may pay is paid with mana as long as it can be: K'rrik's third {B/P} has the answer {B} only once two are
// paid that way, while the line that pays life for the first two leaves enough mana for the third with or without the sacrifice.
func (s *State) sacWays(a Action, p uint8, mana bool) (n int) {
	w := trialStates.Get().(*State)
	defer func() {
		if recover() != nil {
			w, n = new(State), 0 // left half way through a step
		}
		trialStates.Put(w)
	}()
	w.CopyFrom(s)
	w.offerM &^= offerTrial
	w.cfg |= cfgNoElide
	undos, k := w.undos, w.k()
	w.Apply(a)
	w.offerM |= offerTrial
	var d Decision
	for range 80 {
		if w.StepInto(&d); w.undos != undos || w.g.stalled != 0 {
			return 0
		}
		if d.Kind == DkNone || d.Kind == DkPriority || d.Player != p {
			return n
		}
		if w.bld().bfl&bflPipsFirst != 0 && w.bld().pickN == 0 && d.Kind == DkChoose && d.Sub == ChGenConvoke && k.t.Cards[w.bld().e.card].Cost.X == 0 {
			return n // the pips are answered, each payable; what is tapped for them (kw_convokefit.go) sets no cost
		}
		if d.Kind == DkChoose && (d.Sub == ChX || d.Sub == ChAltAdd || d.Sub == ChMultikick || d.Sub == ChGenPip) || d.Kind == DkModes {
			n += int(d.N)
		}
		if mana && d.Kind == DkChoose && d.Sub == ChGenPip {
			w.Apply(d.Options[0])
			continue
		}
		w.Apply(d.Options[d.N-1])
	}
	return n
}

// sacTapFirst taps the creature about to be sacrificed for its own mana (Llanowar Elves) or the mana an effect lets it tap for (an
// Eldrazi Spawn beside Path of Annihilation): the sacrifice asks for no untapped one (CR 605.3a, 701.21a), and its mana is lost
// otherwise. own is the mana it makes plus one, as the search that found the payment chose it (sacOwnTaps); 0 leaves it to
// sacOwnGuess.
func (s *State) sacTapFirst(k *prep, p uint8, vic Slot, own uint8) {
	mask, gi := s.sacOwnMask(k, p, vic)
	if mask == 0 {
		return
	}
	col := int(own) - 1
	if own == 0 {
		col = s.sacOwnGuess(k, mask)
	}
	if gi >= 0 {
		s.tapXGrantDo(k, p, tapXStep{kind: tapXGrant, sl: vic, cand: NoSlot, cand2: NoSlot, col: uint8(col), gi: gi})
		return
	}
	s.sacTapSource(p, vic, col)
}

// sacTapSource taps the source at sl for col, if a tap is all that takes.
func (s *State) sacTapSource(p uint8, sl Slot, col int) {
	t := s.fork()
	m, ok := t.TapForMana(p, s.perms[sl].obj, col)
	if ok && m.Plain {
		s.CopyFrom(t)
	}
	s.unfork()
}

const maxLostTaps = 8

// sacLostTaps lists in out the sacrifices to the source at sl that cost play a a colour of another source, with that source tapped
// for it first (CR 605.3a): an Island with Omo's everything counter makes {G} only while Omo is there, so it pays Temperamental
// Oozewagg's {2}{G} beside Phyrexian Tower, which takes Omo, only when it is tapped before.
func (s *State) sacLostTaps(k *prep, p uint8, a Action, sl Slot, vics []Slot, out *[maxLostTaps]tapXStep) int {
	if !s.planFees() || DebugNoSacAsk || s.ctl != ctlPriority || s.prio != p {
		return 0
	}
	given := slotMask{} // sources that make more than their card does: only these can lose a colour
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		if x := m.first(); x != sl && s.canTapForMana(k, x) && s.srcMaskAt(s.manaPCAt(k, x), x)&^srcMask(&k.cards[s.cardAt(x)]) != 0 {
			given = given.with(x)
		}
	}
	if !given.any() {
		return 0
	}
	cost, _, _, ok := s.grantPlayCost(k, p, a, true)
	if !ok {
		return 0
	}
	pips := pipMaskOf(&cost)
	n := 0
	for _, vic := range vics {
		st := tapXStep{sl: sl, cand: vic, cand2: NoSlot}
		t := s.fork()
		t.tapXDo(k, p, st)
		for m := given; m.any(); m = m.rest() {
			x := m.first()
			if x == vic {
				continue
			}
			lost := s.srcMaskAt(s.manaPCAt(k, x), x) & pips
			if t.occ.has(x) && t.canTapForMana(k, x) {
				lost &^= t.srcMaskAt(t.manaPCAt(k, x), x)
			}
			for ; lost != 0 && n < len(out); lost &= lost - 1 {
				st.pre, st.preCol = x, uint8(bits.TrailingZeros8(lost))+1
				out[n] = st
				n++
			}
		}
		s.unfork()
	}
	return n
}

// sacTapsFirst reports whether st sacrifices a permanent that taps for its own mana first, or another source does (sacLostTaps). That step is played before the cast, as
// the search found it: the payment, where another sacrifice may wait (planSacPay), would lose that mana.
func (s *State) sacTapsFirst(k *prep, p uint8, st *tapXStep) bool {
	return st.kind == tapXAct && st.cand != NoSlot && k.sacXOf(s.cardAt(st.sl)) && (st.preCol != 0 || s.sacOwnAny(k, p, st.cand))
}

// sacOwnMask is the mana that the permanent at vic can still make before it is sacrificed for mana, where that is played, and the
// granted ability that makes it, -1 for its own.
func (s *State) sacOwnMask(k *prep, p uint8, vic Slot) (uint8, int16) {
	if s.ctl != ctlPriority {
		return 0, -1
	}
	return s.sacOwnMaskAsk(k, p, vic)
}

// sacOwnMaskAsk is sacOwnMask also while a question of p's play at priority is open.
func (s *State) sacOwnMaskAsk(k *prep, p uint8, vic Slot) (uint8, int16) {
	if !s.planFees() || DebugNoSacAsk || s.prio != p || s.perms[vic].flags&pfTapped != 0 {
		return 0, -1
	}
	if s.canTapForMana(k, vic) {
		return s.srcMaskAt(s.manaPCAt(k, vic), vic), -1
	}
	gi := s.sacTapGrant(k, vic)
	if gi < 0 {
		return 0, -1
	}
	return s.srcMaskAt(s.grantView(k.gen, gi, vic), vic), gi
}

// sacOwnAny: the permanent at vic can make some.
func (s *State) sacOwnAny(k *prep, p uint8, vic Slot) bool {
	mask, _ := s.sacOwnMask(k, p, vic)
	return mask != 0
}

// sacTapGrant is the granted ability "{T}: Add one mana" vic can activate, free and spent on anything, -1 for none.
func (s *State) sacTapGrant(k *prep, vic Slot) int16 {
	var gis [maxGrants]int16
	if k.gen == nil || !s.grantsLive(k) || !s.grantTapOK(k, vic) {
		return -1
	}
	for _, gi := range gis[:s.grantIdxs(k, vic, &gis)] {
		pc := s.grantView(k.gen, gi, vic)
		if pc.manaTap && !pc.grantSac && !pc.manaSac && !pc.manaSacOnly && !pc.manaMulti && !pc.manaChosen && grantCostLife(pc) == 0 &&
			k.gen.grantRestr[gi] == 0 && s.srcMaskAt(pc, vic) != 0 {
			return gi
		}
	}
	return -1
}

// sacOwnGuess is one kind of mask: a pip of the play's printed cost if there is one, else the first.
func (s *State) sacOwnGuess(k *prep, mask uint8) int {
	if r := s.sacRec(); r != nil && r.mode != sacOff && r.act.Kind() != AkActivate {
		cost := &k.t.Cards[s.objs[Obj(r.act.Source())].card].Cost
		for c := range kop.NumManaKinds {
			if c != kop.B && mask>>c&1 != 0 && cost.Pips[c] != 0 {
				return c // a colour the spell needs
			}
		}
	}
	return bits.TrailingZeros8(mask)
}

// DebugOneSacTap has the searches try only sacOwnGuess's mana (mutation tests).
var DebugOneSacTap bool

// sacOwnTaps lists in out, each plus one, the kinds of mana that the searches for play a try from the permanent at vic before it is
// sacrificed for mana: the guess, then every other pip of the play's whole cost, its kicker included, for which the guess may be
// wrong (Nightshade Dryad makes any colour: {R} for a kicked Voidpouncer, where a Wastes makes the {C}). 0 alone: it makes none, or
// one kind.
func (s *State) sacOwnTaps(k *prep, p uint8, a Action, vic Slot, out *[kop.NumManaKinds]uint8) int {
	out[0] = 0
	mask, _ := s.sacOwnMask(k, p, vic)
	if mask&(mask-1) == 0 || DebugOneSacTap {
		return 1
	}
	pips := uint8(1<<kop.NumManaKinds - 1)
	if cost, _, _, ok := s.grantPlayCost(k, p, a, true); ok && hybN(&cost) == 0 {
		pips = pipMaskOf(&cost)
	}
	guess := s.sacOwnGuess(k, mask)
	out[0] = uint8(guess) + 1
	n := 1
	for m := mask & pips &^ (1 << guess); m != 0; m &= m - 1 {
		out[n] = uint8(bits.TrailingZeros8(m)) + 1
		n++
	}
	return n
}
