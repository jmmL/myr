package dirac

import (
	"slices"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// The sacrifice in a play's own cost, chosen before its mana is made.
//
// gorge makes a play's mana first and then asks what to sacrifice (costObjectAsks after manaWindowAsk), so a permanent that makes mana by
// being sacrificed is no longer there to be chosen once the planner has spent it: Eviscerator's Insight beside a Forest, Solar Transformer
// with energy and a Treasure was paid with the Treasure's {B}, and only the Transformer could be sacrificed. But its player chooses both:
// {B} for an energy and the Treasure as the sacrifice is as legal (CR 601.2b, 601.2g, 601.2h, 602.2b). Where games are played and not
// compared with gorge (Config.PlanFees) the sacrifice is therefore asked first when such a permanent is among the candidates, each of
// them tried to the end of the play, and the mana is made without sacrificing what was chosen. It may still tap for mana.

// DebugSacCostLate asks for the sacrifice after the mana (mutation tests).
var DebugSacCostLate bool

// DebugSacCostTwoTries has the trials of a play choose only the first or the last candidate (mutation tests).
var DebugSacCostTwoTries bool

// DebugSacCostPromised leaves the creature chosen for Phyrexian Tower among the candidates (mutation tests).
var DebugSacCostPromised bool

// DebugSacCostBesideTaps asks it first for a cast with improvise or convoke too (mutation tests).
var DebugSacCostBesideTaps bool

// sacCostTries is the candidates a trial of a sacrifice for mana goes through after the first.
const sacCostTries = 3

// build.sacCost
const (
	sacCostNew  uint8 = iota // not looked at yet
	sacCostAsk               // asked before the mana; what is picked makes no mana by being sacrificed
	sacCostLate              // asked after it
)

// sacCostFirst poses the next sacrifice of the play's cost, before its mana is made; false: none is to be asked here.
func (s *State) sacCostFirst(k *prep, d *Decision) bool {
	b := s.bld()
	if b.sacCost == sacCostLate || s.solverBuild() || !k.sacMana || !s.planFees() || DebugSacCostLate {
		return false
	}
	if b.sacCost == sacCostNew {
		if b.sacCost = sacCostLate; !s.sacCostSpendable(k) {
			return false
		}
		b.sacCost = sacCostAsk
	}
	if s.costPickOptions(k, d, kop.CostSac) {
		if s.ctl != ctlBuild {
			return true // too few: the play is taken back
		}
		s.sacCostPromised(d)
		if d.N == 0 {
			b.sacCost, b.pickK, b.pickLeft = sacCostLate, 0, 0
			return false
		}
		if s.offerM&offerTrial != 0 {
			s.sacCostOrder(k, d)
			return true
		}
		if s.sacCostKeep(d) || b.pickN != 0 && b.pickKs[b.pickN-1] == pkSac {
			return true
		}
		b.sacCost, b.pickK, b.pickLeft = sacCostLate, 0, 0 // no such answer completes the play: as it was
		d.N = 0
		return false
	}
	s.sacCostEnergy(k)
	return false
}

// sacCostSpendable: the play under way still owes mana and a sacrifice, and what could be sacrificed includes a source that makes mana
// by being sacrificed.
func (s *State) sacCostSpendable(k *prep) bool {
	b := s.bld()
	e := &b.e
	if e.kind != seSpell && e.kind != seAbility || e.flags&sfFree != 0 || e.faceDown() || b.pickK != 0 || b.donePicks&pkSac != 0 || b.bfl&(bflManaStep|bflMsDone) != 0 {
		return false
	}
	pc := s.buildPickCost(k)
	if pc == nil || pc.Flags&kop.CostSac == 0 || !s.anySacSource(k, SeatIx(e.ctrl)) {
		return false
	}
	if cost := s.buildCost(k); s.poolPays(e.ctrl, &cost) {
		return false
	}
	if h := s.castFromHandBy(e, e.ctrl); e.kind == seSpell && !DebugSacCostBesideTaps && (s.isImprovise(k, e.ctrl, e.card, e.obj, h) || s.hasConvoke(k, e.ctrl, e.card, e.obj, h)) {
		return false // a trial line can't try both the taps announced and what to sacrifice: asked after the mana, as gorge does
	}
	src := s.srcSlot()
	for m := s.ctrlM[SeatIx(e.ctrl)]; m.any(); m = m.rest() {
		if sl := m.first(); s.sacCostSource(k, sl) && s.matchPerm(k, pc.Filter, sl, e.ctrl, src) && !s.sacBlocked(k, sl) {
			return true
		}
	}
	return false
}

// sacCostSource: the permanent at sl makes mana by being sacrificed.
func (s *State) sacCostSource(k *prep, sl Slot) bool {
	pc := s.manaPCAt(k, sl)
	return pc.manaSac && s.canTapForManaPC(k, sl, pc) || pc.manaSacOnly && s.canSacOnlyNow(k, sl, pc)
}

// sacCostKeep leaves in d the answers that complete the play, and reports whether there is one.
func (s *State) sacCostKeep(d *Decision) bool {
	w := trialStates.Get().(*State)
	var keep Decision
	for _, a := range d.Options[:d.N] {
		if s.finishes(&w, a, d.Player) {
			keep.add(a)
		}
	}
	trialStates.Put(w)
	if keep.N == 0 {
		return false
	}
	d.N = uint16(copy(d.Options[:], keep.Options[:keep.N]))
	return true
}

// sacCostPromised takes the creature out of d that was already chosen for a mana ability yet to be activated (Phyrexian Tower,
// mana_sacask.go).
func (s *State) sacCostPromised(d *Decision) {
	r := s.sacRec()
	if r == nil || r.mode != sacArmed || DebugSacCostPromised {
		return
	}
	n := uint16(0)
	for _, a := range d.Options[:d.N] {
		if !slices.Contains(r.picks[min(r.done, r.n):r.n], Obj(a.Source())) {
			d.Options[n] = a
			n++
		}
	}
	d.N = n
}

// sacCostOrder puts what makes no mana by being sacrificed first: a trial answers with the first option or the last.
func (s *State) sacCostOrder(k *prep, d *Decision) {
	j := 0
	for i, a := range d.Options[:d.N] {
		if !s.sacCostSource(k, s.objs[Obj(a.Source())].slot) {
			copy(d.Options[j+1:i+1], d.Options[j:i])
			d.Options[j] = a
			j++
		}
	}
}

// sacCostAsked: the question posed is that sacrifice.
func (s *State) sacCostAsked() bool {
	return s.ctl == ctlBuild && s.bld().sacCost == sacCostAsk && s.bld().stage == bsMana && s.bld().pickK == pkSac
}

// sacCostPicked: the permanent at sl was chosen so for the play under way.
func (s *State) sacCostPicked(sl Slot) bool {
	return s.buildLive() && s.bld().sacCost == sacCostAsk && s.pickedKind(s.perms[sl].obj, pkSac)
}

// sacCostEnergy taps what no plan holds, a source of a chosen colour for energy (Solar Transformer), as few as pay the mana that the
// planner can't make with the sacrifice out of it.
func (s *State) sacCostEnergy(k *prep) {
	b := s.bld()
	e := &b.e
	p := e.ctrl
	if b.sacCost != sacCostAsk || !s.sacEnergy(k, p).any() {
		return
	}
	cost := xFolded(s.buildCost(k), int(e.x))
	if hybN(&cost) != 0 || cost.Phyrexian() {
		return
	}
	var held slotMask
	if e.kind == seAbility { // what its own cost taps
		if sl := s.srcSlot(); sl != NoSlot && k.t.Cards[e.card].Abilities[e.ab].Cost.Flags&kop.CostTap != 0 {
			held.set(sl)
		}
	}
	var srcs, cols [sacEnergyMax]int
	n := 0
	for m := s.sacEnergy(k, p).andNot(held); m.any() && n < sacEnergyMax; m = m.rest() {
		srcs[n] = int(m.first())
		n++
	}
	rd := s.payDescNow(NoObj)
	for use := 0; use <= n; use++ { // seat-ok: how many are tapped
		if s.sacEnergyFit(k, p, cost, &rd, held, srcs[:n], cols[:n], use) {
			for i, col := range cols[:n] {
				if col >= 0 {
					s.ctrGap(k, p, Slot(srcs[i]), col)
				}
			}
			return
		}
	}
}

// Phyrexian Tower beside such a cost. A payment makes no sacrifice for mana that it can do without, and Eviscerator's Insight can do
// without the Tower's when a Treasure pays and Solar Transformer is sacrificed. But with a creature sacrificed to the Tower its {B}{B}
// pays, and the Treasure can be the sacrifice. So the Tower's ability is then offered as a play of its own (mana_sacoffer.go).

// DebugNoSacSoloSpares leaves that offer out (mutation tests).
var DebugNoSacSoloSpares bool

// sacSoloSpares: with one of the creatures sacrificed to the source at sl, some play in opts can sacrifice for its cost what it can't now.
func (s *State) sacSoloSpares(k *prep, opts []Action, p uint8, sl Slot) bool {
	if DebugNoSacSoloSpares || !s.offerAll(p) || !s.planFees() || s.offerM&offerTrial != 0 || s.pool != nil && s.pool.noSpares {
		return false
	}
	var cs [MaxPerm]Slot
	var w *State
	nc := s.tapXCands(k, p, sl, &cs)
	for _, a := range opts {
		if !s.sacInCost(k, a) {
			continue
		}
		could := s.sacCostSpent(k, a, p)
		if !could.any() {
			continue
		}
		have := s.sacCostChoices(a, p)
		if !could.andNot(have).any() {
			continue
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
			if w.g.stalled == 0 && w.win < 0 && w.sacCostChoices(a, p).andNot(have).any() {
				return true
			}
		}
	}
	return false
}

// sacInCost: play a sacrifices a permanent for its cost.
func (s *State) sacInCost(k *prep, a Action) bool {
	c := s.objs[Obj(a.Source())].card
	switch cd := &k.t.Cards[c]; a.Kind() {
	case AkPass, AkPlayLand, AkTurnFaceUp:
		return false
	case AkActivate:
		return int(a.Mode()) < len(cd.Abilities) && cd.Abilities[a.Mode()].Cost.Flags&kop.CostSac != 0
	default:
		return spellAddCost(k, c).Flags&kop.CostSac != 0 || cd.HasEmerge
	}
}

// sacCostSpent is the permanents that play a could sacrifice for its cost and that make mana by being sacrificed: only those can be
// missing from its choices because the mana needs them. An emerge cost is less by what the sacrifice cost, so there all can be.
func (s *State) sacCostSpent(k *prep, a Action, p uint8) (m slotMask) {
	o := &s.objs[Obj(a.Source())]
	pc, src := spellAddCost(k, o.card), NoSlot
	if a.Kind() == AkActivate {
		pc, src = &k.t.Cards[o.card].Abilities[a.Mode()].Cost, o.slot
	} else if k.t.Cards[o.card].HasEmerge {
		return s.ctrlM[SeatIx(p)]
	}
	for b := s.ctrlM[SeatIx(p)]; b.any(); b = b.rest() {
		if sl := b.first(); s.sacCostSource(k, sl) && s.matchPerm(k, pc.Filter, sl, p, src) {
			m.set(sl)
		}
	}
	return m
}

// sacCostChoices is the permanents that play a of p can sacrifice first for its cost.
func (s *State) sacCostChoices(a Action, p uint8) (m slotMask) {
	w := trialStates.Get().(*State)
	defer func() {
		if recover() != nil {
			w, m = new(State), slotMask{} // left half way through a step
		} else {
			w.pool.noSpares = false
		}
		trialStates.Put(w)
	}()
	w.CopyFrom(s)
	w.offerM &^= offerTrial
	if w.pool == nil {
		w.pool = new(ForkPool)
	}
	w.pool.noSpares = true // (its menus leave sacSoloSpares out)
	w.cfg |= cfgNoElide
	undos := w.undos
	w.Apply(a)
	var d Decision
	for range 80 {
		if w.ctl == ctlPriority {
			return m // complete with nothing asked
		}
		if w.StepInto(&d); w.undos != undos || w.g.stalled != 0 || d.Kind == DkNone || d.Kind == DkPriority || d.Player != p {
			return m
		}
		if d.Kind == DkChoose && d.Sub == ChCostSacrifice && w.ctl == ctlBuild {
			for _, o := range d.Options[:d.N] {
				m.set(s.objs[Obj(o.Source())].slot)
			}
			return m
		}
		w.Apply(d.Options[0])
	}
	return m
}
