package dirac

import (
	"math/bits"
	"slices"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// A play that needs the creature it sacrifices for its mana.
//
// Once activated, an ability doesn't need its source (CR 113.7a), so Phyrexian Tower can take Kami of Jealous Thirst for the
// Kami's own {4}{B}. And a total cost is fixed before any mana is made (CR 601.2f, 602.2b), so the Tower can take the creature that
// made the play cheaper: one of the artifacts that Etherium Pteramander's adapt or Refurbished Familiar's affinity counts. The
// searches that find a play's mana before the play can't make either sacrifice: it would end the play, or raise its cost.
//
// So these plays are paid for in the play itself: the rest of the cost first, then the sacrifice. Only what must be tapped through an
// ability granted to it is tapped before the play (CR 605.3a), the creature itself included: Azlask, the Swelling Scourge beside Path
// of Annihilation taps for {G} and is then sacrificed, for its {W}{U}{B}{R}{G}.

// DebugNoSacSelf leaves these plays out (mutation tests).
var DebugNoSacSelf bool

// DebugKickedTapsBeforeSac taps a kicked cast's sources as it begins although the sacrifice comes last (mutation tests).
var DebugKickedTapsBeforeSac bool

// sacSelfOffers adds to p's menu d the plays that only a sacrifice in their payment pays for: an ability whose own source is the
// sacrifice, a play that costs less while the creature is there (Refurbished Familiar's affinity for artifacts with Molten
// Gatekeeper; its cost is fixed before any mana is made, CR 601.2f), and one that the searches lose for another reason: the creature
// permits it (Six gives a card in the graveyard retrace, which matters only as the cast begins, CR 601.2a), taps for mana first
// beside a mana filter (Nightshade Dryad beside Arena of Glory), or is counted by another source (Priest of Titania).
func (s *State) sacSelfOffers(k *prep, d *Decision, p uint8) {
	if s.sacRec() == nil || s.offerM&offerTrial != 0 || !s.planFees() || DebugNoSacAsk || DebugNoSacSelf || !s.sacAnyCand(k, p) {
		return
	}
	// what the rules allow once the mana is there
	w := trialStates.Get().(*State)
	defer trialStates.Put(w)
	w.CopyFrom(s)
	w.offerM = 0
	w.SetPlanFees(false)
	for c := range w.pl[SeatIx(p)].pool {
		w.pl[SeatIx(p)].pool[c] = 40
	}
	var rich Decision
	w.priorityOptions(k, &rich)
	most := s.sacMostMana(k, p, NoSlot)
	for _, a := range rich.Options[:rich.N] {
		if a.Kind() == AkPass || a.Kind() == AkPlayLand || hasOption(d, a) || s.sacTooDear(k, p, a, most) {
			continue
		}
		if s.sacPaysWithSelf(k, a, p) || s.tapCastFinishes(k, a, p) {
			d.add(a)
		}
	}
}

// DebugNoTapCastFinish leaves tapCastFinishes out (mutation tests).
var DebugNoTapCastFinish bool

// tapCastFinishes: a casts a spell that convoke or improvise may pay for and is completed as it stands, without a sacrifice to
// Phyrexian Tower. sacPaysWithSelf tries two ways to tap; these are all of finishes', and slow, so only for the board seen to need
// them: an Eldrazi Spawn sacrificed for {C} leaves the bestowed creature it wore, which convokes (CR 702.103f).
func (s *State) tapCastFinishes(k *prep, a Action, p uint8) bool {
	if DebugNoTapCastFinish || !s.offerAll(p) || !k.gen.anyBestow || !s.anyFreedHostOf(p, k, false).any() || !s.castTapPays(k, p, a) {
		return false
	}
	w := trialStates.Get().(*State)
	ok := s.finishes(&w, a, p)
	trialStates.Put(w)
	return ok
}

// manaMost is no less than the mana a player could have for one play: n of it at most, by of each colour at most.
type manaMost struct {
	n  int
	by [kop.NumManaKinds]int
}

func (m *manaMost) add(n int, cols kop.ColorMask) {
	m.n += n
	for c := range m.by {
		if cols>>c&1 != 0 {
			m.by[c] += n
		}
	}
}

// sacAnyMana is manaMost where it isn't counted.
var sacAnyMana = func() (m manaMost) { m.add(1<<10, kop.ColAny|kop.ColC); return }()

// sacMostMana counts what the sources of p make when each ability is used once and each source taps once, the one at ex left out: a
// play that takes more needs no trial.
func (s *State) sacMostMana(k *prep, p uint8, ex Slot) manaMost {
	if k.gen != nil && k.gen.anyTapExtra || s.rbAny(p) || s.handManaAny(k, p) || s.graveManaAny(k, p) || s.paysLifeForBlack(k, p) || s.sacLeavesMana(k, p) {
		return sacAnyMana
	}
	var m manaMost
	for c, n := range s.pl[SeatIx(p)].pool {
		m.add(int(n), 1<<c)
	}
	granted := 0
	if k.gen != nil && s.grantsLive(k) {
		for i := range k.gen.grantPC {
			granted = max(granted, int(k.gen.grantPC[i].manaN), 1)
		}
	}
	for own := s.ctrlM[SeatIx(p)]; own.any(); own = own.rest() {
		sl := own.first()
		if sl == ex {
			continue
		}
		m.add(granted, kop.ColAny|kop.ColC)
		var tap manaMost // the best of its abilities that tap it, in number and for each colour
		cd := &k.t.Cards[s.cardAt(sl)]
		for j := range cd.Abilities {
			ab := &cd.Abilities[j]
			if ab.Kind != kop.AbMana {
				continue
			}
			n, cols := int(max(ab.ManaN, 1)), ab.ManaColors
			switch {
			case ab.Cost.Flags&(kop.CostTap|kop.CostSacSelf) == 0 && ab.Cost.Mana.MV() == 0 || len(ab.Prog) != 0 && cols == 0:
				return sacAnyMana
			case ab.AFlags&kop.AfManaDynamic != 0:
				if ab.Cost.Flags&^kop.CostTap != 0 || ab.ManaV.K == kop.VX || ab.ManaV.K == kop.VNegX || kop.StoreManaAb(ab) {
					return sacAnyMana
				}
				n = max(s.dynManaN(k, ab, sl), n)
			}
			if cols == 0 {
				cols = kop.ColAny | kop.ColC // chosen, or read off the board
			}
			if ab.ManaEach {
				n *= bits.OnesCount8(uint8(cols))
			}
			if ab.Cost.Flags&kop.CostTap == 0 {
				m.add(n, cols)
				continue
			}
			var one manaMost
			one.add(n, cols)
			tap.n = max(tap.n, one.n)
			for c := range tap.by {
				tap.by[c] = max(tap.by[c], one.by[c])
			}
		}
		m.n += tap.n
		for c := range m.by {
			m.by[c] += tap.by[c]
		}
	}
	return m
}

// sacLeavesMana: a permanent of p has a trigger that may answer the sacrifice with a token or mana (Gleaming Barrier's Treasure).
func (s *State) sacLeavesMana(k *prep, p uint8) bool {
	for m := s.subs[kop.TrigSacrificed].or(s.subs[kop.TrigDies]).or(s.subs[kop.TrigLeaves]).and(s.ctrlM[SeatIx(p)]); m.any(); m = m.rest() {
		for i := range k.t.Cards[s.cardAt(m.first())].Abilities {
			a := &k.t.Cards[s.cardAt(m.first())].Abilities[i]
			if a.Kind == kop.AbTriggered && slices.ContainsFunc(a.Prog, func(in kop.Instr) bool {
				return in.Op == kop.OpCreateToken || in.Op == kop.OpCreateTokenEx || in.Op == kop.OpAddMana
			}) {
				return true
			}
		}
	}
	return false
}

// sacTooDear: play a of p takes more mana than m, or more of one colour.
func (s *State) sacTooDear(k *prep, p uint8, a Action, m manaMost) bool {
	cost, ex, _, ok := s.grantPlayCost(k, p, a, false)
	if !ok || cost.Phyrexian() || s.castTapPays(k, p, a) {
		return false
	}
	if ex != NoSlot { // its {T} is part of the cost, no mana
		m = s.sacMostMana(k, p, ex)
	}
	if unitsOwed(&cost) > m.n {
		return true
	}
	if o := Obj(a.Source()); s.convAnyAll(k, p) || a.Kind() != AkActivate && (s.convAnyType(k, p, o) || s.convAnyColor(k, p, o) || s.convCOpen(k, p, o)) {
		return false
	}
	for c, n := range cost.Pips {
		if int(n) > m.by[c] {
			return true
		}
	}
	return false
}

// sacAnyCand: p has a creature to sacrifice for mana.
func (s *State) sacAnyCand(k *prep, p uint8) bool {
	var cs [MaxPerm]Slot
	for m := s.feeSacs(k, p); m.any(); m = m.rest() {
		if s.tapXCands(k, p, m.first(), &cs) != 0 {
			return true
		}
	}
	return false
}

// reducesCosts: card c has an ability that makes costs less, from the battlefield, or its own cost anywhere (z ZoneCommand).
func reducesCosts(t *kop.Table, c CardID, z kop.Zone) bool {
	for i := range t.Cards[c].Abilities {
		a := &t.Cards[c].Abilities[i]
		if a.Kind == kop.AbStatic && (a.Static.Kind == kop.StatReduceCost && (a.Static.Zone == kop.ZoneCommand) == (z == kop.ZoneCommand) ||
			a.Static.Kind == kop.StatReduceAbility && z != kop.ZoneCommand) {
			return true
		}
	}
	return false
}

// ownPrice: a casts a card with an ability that makes it cost less.
func (s *State) ownPrice(k *prep, a Action) bool {
	return reducesCosts(k.t, s.objs[Obj(a.Source())].card, kop.ZoneCommand)
}

// sacPaysWithSelf: play a is completed when its own source is sacrificed for its mana, or when another creature is. For a spell that
// improvise or convoke pays for, also when none is.
func (s *State) sacPaysWithSelf(k *prep, a Action, p uint8) bool {
	r := s.sacRec()
	was := *r
	defer func() { *r = was }()
	if a.Kind() == AkActivate {
		*r = sacAskRec{act: a, n: 1, max: 1, offer: true}
		if r.picks[0] = Obj(a.Source()); s.sacTry(k, p) {
			return true
		}
	}
	if s.castTapPays(k, p, a) { // the searches lose it because they count on the sacrifice, which it doesn't need
		if *r = (sacAskRec{act: a, offer: true}); s.sacTry(k, p) {
			return true
		}
	}
	*r = sacAskRec{act: a, max: 1, offer: true}
	return s.sacVictims(k, p).any()
}

// sacFirstOK: the play in r takes one sacrifice, already chosen, for its mana. Then the rest of the cost can be paid for by itself,
// whatever makes it, and the sacrifice comes last (r.first): the payment has no order of sources to get wrong, and no search has to
// look for the sacrifice too.
func (s *State) sacFirstOK(r *sacAskRec) bool {
	return !r.solo && r.max == 1 && r.n == 1 && !DebugNoSacSelf
}

// sacFirstBest: that payment is tried before the searches: for an ability, and a cast that such a creature may make cheaper. For any
// other cast it is what is left when they find nothing.
func (s *State) sacFirstBest(k *prep, r *sacAskRec) bool {
	return r.act.Kind() == AkActivate || r.act.Kind() == AkCast &&
		(s.ownPrice(k, r.act) || reducesCosts(k.t, s.objs[r.picks[0]].card, kop.ZoneBattlefield))
}

// sacFirstLive: the play under way is paid for in that way.
func (s *State) sacFirstLive() bool {
	r := s.sacRec()
	return r != nil && r.mode >= sacLive && r.first
}

// sacTryFirst is sacTry by such a payment. Where that isn't enough the creature taps for each kind of mana it can make before the rest
// is looked for (r.tap): the search could take an Eldrazi Spawn for its own {C}, or Nightshade Dryad for a colour that lands make.
// Then the same with what the payment's own planner leaves out tapped before the play (r.loose).
func (s *State) sacTryFirst(k *prep, p uint8, r *sacAskRec) bool {
	r.first = true
	var mask uint8
	if sl := s.objs[r.picks[0]].slot; sl != NoSlot {
		mask = s.sacFirstMask(k, p, r.act, sl)
	}
	for _, r.loose = range [2]bool{false, true} {
		if r.loose && !s.sacLoose(k, p, r.act).any() {
			break
		}
		if r.tap = 0; s.sacTryLines(k, p, r) {
			return true
		}
		for m := mask; m != 0; m &= m - 1 {
			if r.tap = uint8(bits.TrailingZeros8(m)) + 1; s.sacTryLines(k, p, r) {
				return true
			}
		}
	}
	r.first, r.loose, r.tap = false, false, 0
	if s.castTapPays(k, p, r.act) && s.sacEnergy(k, p).any() {
		// a spell that improvise or convoke pays for makes the sacrifice in its own window, also after such a source's colour
		if r.loose = true; s.sacTryLines(k, p, r) {
			return true
		}
		r.loose = false
	}
	return false
}

// sacFirstMask is the kinds of mana that the creature at sl can tap for before it is sacrificed, those that play a has no pip of
// left out but for one.
func (s *State) sacFirstMask(k *prep, p uint8, a Action, sl Slot) (mask uint8) {
	if _, gi := s.sacOwnMask(k, p, sl); gi < 0 && k.sacMana && s.sacSelfMana(k, sl) {
		return 0 // its own ability sacrifices it
	}
	var owns [kop.NumManaKinds]uint8
	if n := s.sacOwnTaps(k, p, a, sl, &owns); n > 1 {
		for _, own := range owns[:n] {
			mask |= 1 << (own - 1)
		}
		return mask
	}
	mask, _ = s.sacOwnMask(k, p, sl)
	return mask
}

// sacLoose is p's sources that can tap for play a but are in no plan: one mana of each of several colours (Bloom Tender), or mana
// that only some plays may use, this one among them (Sage of the Unknowable, CR 106.6).
func (s *State) sacLoose(k *prep, p uint8, a Action) slotMask {
	m := s.scriptGaps(k, p).or(s.sacEnergy(k, p))
	if k.restrSrc {
		d := s.grantPayDesc(k, a)
		for b := s.ctrlM[SeatIx(p)]; b.any(); b = b.rest() {
			if sl := b.first(); s.sacLooseAb(k, p, sl, &d) != nil {
				m.set(sl)
			}
		}
	}
	return m
}

// sacLooseAb is the restricted ability "{T}: Add <mana of one kind>" that the source at sl can activate for d, nil for none.
func (s *State) sacLooseAb(k *prep, p uint8, sl Slot, d *payDesc) *kop.Ability {
	if s.perms[sl].flags&pfTapped != 0 || s.activationSick(k, sl) || s.genLost(k, sl) || k.gen != nil && k.gen.anyCantAct && s.actForbidden(k, sl, true) {
		return nil
	}
	cd := &k.t.Cards[s.cardAt(sl)]
	for j := range cd.Abilities {
		if ab := &cd.Abilities[j]; ab.Kind == kop.AbMana && ab.AFlags == 0 && ab.ManaRestrict != 0 && ab.Cost.Flags == kop.CostTap &&
			ab.Cost.Mana == (kop.ManaCost{}) && bits.OnesCount8(uint8(ab.ManaColors)) == 1 && s.restrSrcAdmits(k, p, sl, ab, d) {
			return ab
		}
	}
	return nil
}

// sacLooseTap taps them, before play a (CR 605.3a).
func (s *State) sacLooseTap(k *prep, p uint8, a Action) {
	d := s.grantPayDesc(k, a)
	for m := s.sacLoose(k, p, a).andNot(s.sacEnergy(k, p)); m.any(); m = m.rest() { // (those choose a colour: sacEnergyTap)
		sl := m.first()
		ab := s.sacLooseAb(k, p, sl, &d)
		if ab == nil {
			var held [kop.NumManaKinds]uint8
			s.tapGap(k, p, sl, slotMask{}, &held)
			continue
		}
		s.perms[sl].flags |= pfTapped
		s.touchSl(sl)
		s.manaTapped(k, sl)
		if !s.floatRestrAb(k, p, sl, ab, bits.TrailingZeros8(uint8(ab.ManaColors)), max(ab.ManaN, 1)) {
			s.capFull(StallRestrSrc)
		}
		s.tapExtraStall(k, sl)
	}
}

// DebugNoSacEnergy leaves sacEnergy's sources to their plain {T} (mutation tests).
var DebugNoSacEnergy bool

// sacEnergy is p's sources that can tap for a colour of choice at a price beside their plain {T}: Solar Transformer for {E}.
func (s *State) sacEnergy(k *prep, p uint8) (m slotMask) {
	if DebugNoSacEnergy {
		return m
	}
	for b := s.scriptCtr(k, p); b.any(); b = b.rest() {
		c := s.cardAt(b.first())
		if a := k.ctrAbOf(c); k.ctrSecond(c) && kop.CtrTapSecondManaAb(a) && ctrAnyColour(a) {
			m.set(b.first())
		}
	}
	return m
}

// sacEnergyMax is the most such sources whose colours are searched together.
const sacEnergyMax = 3

// sacEnergyTap taps as few of them as it finds for colours that play a owes, before the play (CR 605.3a), so that the other sources
// and the sacrifice to come pay the rest. What else pays isn't always known yet: improvise or convoke, a price that depends on the
// target, mana for some plays only (Sage of the Unknowable), life for {B} (K'rrik, Son of Yawgmoth). Where the whole cost finds no
// colours the coloured pips alone do, and the trial of the play decides.
func (s *State) sacEnergyTap(k *prep, p uint8, a Action) {
	vic := s.objs[s.sacRec().picks[0]].slot
	if vic == NoSlot || !s.sacEnergy(k, p).any() {
		return
	}
	taps := s.castTapPays(k, p, a)
	cost, _, _, ok := s.grantPlayCost(k, p, a, true)
	if !ok && a.Kind() == AkCast { // one that no search prices
		c := s.castFaceCard(k, a)
		cost, ok = s.adjustCost(k, p, c, Obj(a.Source()), k.t.Cards[c].Cost), true
	}
	sl := s.sacFirstSource(k, p, vic)
	if cost.Phyrexian() { // life may pay those pips
		cost.Hyb, cost.HybOrd, cost.Tb, cost.Generic = [5]kop.ColorMask{}, 0, 0, 0
	}
	if !ok || sl == NoSlot || cost.Hyb[0] == kop.HybTwobrid {
		return
	}
	cost.X = 0
	cost = s.sacFirstRest(k, p, sl, vic, cost)
	if taps {
		cost.Generic = 0
	}
	held := slotMask{}.with(sl).with(vic)
	var srcs, cols [sacEnergyMax]int
	n := 0
	for m := s.sacEnergy(k, p).andNot(held); m.any() && n < sacEnergyMax; m = m.rest() {
		srcs[n] = int(m.first())
		n++
	}
	rd := s.grantPayDesc(k, a)
	for pass := range 2 {
		for use := 1 - pass; use <= n; use++ { // seat-ok: the pass (the second time also none: they are payable as they are)
			if s.sacEnergyFit(k, p, cost, &rd, held, srcs[:n], cols[:n], use) {
				for i, col := range cols[:n] {
					if col >= 0 {
						s.ctrGap(k, p, Slot(srcs[i]), col)
					}
				}
				return
			}
		}
		cost.Generic = 0
	}
}

// sacEnergyFit finds the colours (cols, -1 for none) with which exactly use of srcs leave a cost that the sources outside held pay.
func (s *State) sacEnergyFit(k *prep, p uint8, cost kop.ManaCost, rd *payDesc, held slotMask, srcs, cols []int, use int) bool {
	if h := hybN(&cost); h != 0 { // each announcement of the hybrid pips
		for col := range kop.NumManaKinds {
			if one := cost; one.Hyb[h-1]>>col&1 != 0 {
				one.Hyb[h-1] = 0
				one.Pips[col]++
				if s.sacEnergyFit(k, p, one, rd, held, srcs, cols, use) {
					return true
				}
			}
		}
		return false
	}
	if len(srcs) == 0 {
		if use != 0 {
			return false
		}
		pc := cost
		pk := planner{dry: true, try: true, rd: *rd, rdSet: true}
		s.hideTaps(held)
		s.tapForPK(k, p, &pc, 0, NoObj, false, false, &pk)
		s.unhide(held)
		return pk.found || s.poolPays(p, &cost)
	}
	if use > 0 && s.scriptCtr(k, p).has(Slot(srcs[0])) {
		for col := range 5 {
			if cost.Pips[col] <= s.pl[SeatIx(p)].pool[col] {
				continue
			}
			t := s.fork()
			t.ctrGap(k, p, Slot(srcs[0]), col)
			ok := t.sacEnergyFit(k, p, cost, rd, held, srcs[1:], cols[1:], use-1)
			s.unfork()
			if ok {
				cols[0] = col
				return true
			}
		}
	}
	cols[0] = -1
	return s.sacEnergyFit(k, p, cost, rd, held, srcs[1:], cols[1:], use)
}

// sacFirstSearched: that was the whole search for the play's mana. The other searches go on after it where a source is there that it
// doesn't know (a filter, a counter for mana), or where they are short.
func (s *State) sacFirstSearched(k *prep, p uint8, r *sacAskRec) bool {
	return r.act.Kind() == AkActivate && k.gen != nil && s.grantsLive(k) && !s.scriptFilt(k, p).any() && !s.scriptCtr(k, p).any()
}

// sacFirstSource is the source that makes the sacrifice of the permanent at vic, NoSlot for none.
func (s *State) sacFirstSource(k *prep, p uint8, vic Slot) Slot {
	var cs [MaxPerm]Slot
	for m := s.feeSacs(k, p); m.any(); m = m.rest() {
		if sl := m.first(); sl != vic && slices.Contains(cs[:s.tapXCands(k, p, sl, &cs)], vic) {
			return sl
		}
	}
	return NoSlot
}

// sacFirstHeld is the source and the creature of the sacrifice that the play under way makes last, NoSlot where there is none to come.
func (s *State) sacFirstHeld(k *prep, p uint8) (sl, vic Slot) {
	if r := s.sacRec(); s.sacFirstLive() && r.done == 0 {
		if vic = s.objs[r.picks[0]].slot; vic != NoSlot {
			return s.sacFirstSource(k, p, vic), vic
		}
	}
	return NoSlot, NoSlot
}

// sacFirstRest is cost less the mana that the source at sl makes with the permanent at vic.
func (s *State) sacFirstRest(k *prep, p uint8, sl, vic Slot, cost kop.ManaCost) kop.ManaCost {
	t := s.fork()
	defer s.unfork()
	t.perms[vic].flags |= pfTapped // its own mana is no part of the sacrifice's
	t.sacFloat(k, p, sl, vic)
	for c, n := range t.pl[SeatIx(p)].pool {
		n -= s.pl[SeatIx(p)].pool[c]
		pips := min(n, cost.Pips[c])
		cost.Pips[c] -= pips
		cost.Generic -= min(n-pips, cost.Generic)
	}
	return cost
}

// sacFirstGrants activates the granted abilities that the rest of play a takes, before the play as the other searches do. It
// reports whether the play is paid for this way.
func (s *State) sacFirstGrants(k *prep, a Action, p uint8) bool {
	r := s.sacRec()
	if r == nil || r.mode != sacLive || !r.first || r.act != a {
		return false
	}
	vic := s.objs[r.picks[0]].slot
	if k.gen == nil || !s.grantsLive(k) || vic == NoSlot {
		return true
	}
	cost, ex, need, ok := s.grantPlayCost(k, p, a, true)
	sl := s.sacFirstSource(k, p, vic)
	if !ok || sl == NoSlot || cost.X != 0 || hybN(&cost) != 0 {
		return true
	}
	cost = s.sacFirstRest(k, p, sl, vic, cost)
	held := slotMask{}.with(sl)
	if r.tap != 0 {
		held = held.with(vic)
	}
	s.hideTaps(held)
	var g grantSrch
	if s.grantSearch(k, p, &cost, ex, s.grantPayDesc(k, a), need, &g) && g.np != 0 {
		s.grantApply(k, &g)
	}
	s.unhide(held)
	return true
}

// sacFirstPay pays cost, the mana of the play under way: the rest, then the sacrifice. The cost is fixed by now, so a creature that
// made it cheaper can be the one (CR 601.2f, 602.2b).
//
//go:noinline
func (s *State) sacFirstPay(k *prep, p uint8, cost kop.ManaCost) {
	r := s.sacRec()
	if r == nil || r.mode < sacLive || !r.first || r.done != 0 || cost.X != 0 || hybN(&cost) != 0 || cost.Phyrexian() ||
		s.bld().e.kind == seSpell && s.tapPaysEntry(k, &s.bld().e) {
		return
	}
	vic := s.objs[r.picks[0]].slot
	if vic == NoSlot || s.costTakes(vic) {
		return
	}
	sl := s.sacFirstSource(k, p, vic)
	if sl == NoSlot {
		return
	}
	if e := &s.bld().e; e.kind == seSpell && s.rbAny(p) {
		cost = s.restrShort(k, p, e.card, s.restrOriginOfEntry(e), cost) // what floats for this spell alone pays first
	}
	if s.bld().e.kind == seSpell {
		cost = s.buildRider(k, cost) // mana of any type or colour pays
	}
	rest := s.sacFirstRest(k, p, sl, vic, cost)
	held := slotMask{}.with(sl)
	if k.sacMana && s.sacSelfMana(k, vic) {
		held = held.with(vic)
	}
	s.hideTaps(held)
	if e := &s.bld().e; e.kind == seSpell && s.spellTgtDep(k, p, e.card, e.obj) && s.sacFirstSpare(k, p, cost) {
		s.unhide(held)
		return
	}
	pk := planner{try: true}
	s.tapForPK(k, p, &rest, 0, NoObj, false, false, &pk)
	s.unhide(held)
	if s.poolPays(p, &rest) && !s.manaAskWaiting() {
		s.tapXDo(k, p, tapXStep{kind: tapXAct, sl: sl, cand: vic, cand2: NoSlot})
	}
}

// sacFirstSpare: the target chosen makes the spell cheap enough for the sources left and one {C} of the sacrifice's own source
// (Luminous Rebuke at a creature that tapped for mana), so nothing has to be sacrificed.
func (s *State) sacFirstSpare(k *prep, p uint8, cost kop.ManaCost) bool {
	cost.Generic = max(cost.Generic, 1) - 1
	if s.poolPays(p, &cost) {
		return true
	}
	pk := planner{dry: true, try: true}
	s.tapForPK(k, p, &cost, 0, NoObj, false, false, &pk)
	return pk.found
}

// sacFirstPayLowered is sacFirstPay for a cast that pays through its window: that window then finds its mana floating.
func (s *State) sacFirstPayLowered(k *prep, p uint8, cost kop.ManaCost) {
	if s.sacFirstPay(k, p, cost); s.bld().bfl&bflCostFixed == 0 {
		if r := s.sacRec(); r != nil && r.first && r.done != 0 {
			s.bld().bfl |= bflCostFixed
		}
	}
}
