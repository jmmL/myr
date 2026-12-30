package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Abstruse Appropriation's colourless-mana conversion (ManaConversion$
// C->AnyColor, CR 609.4b): the controller may spend colourless mana as
// though it were mana of any colour to cast the card its Effect exiled. gorge
// reads it as the payment's ManaConvert set, whose Conv is wild for {C}
// alone (pay.ApplyConversionTo): the planner prices the printed pips, and the
// wildness applies as the pool is spent -- each coloured pip takes its own
// colour first, else a floating {C}; coloured mana never covers another
// colour's pip and a {C} pip is not widened. The kernel carries it as a
// permission-record rider (kop.MayPlayConvC on the OpMayPlay C, mayTurnConvC
// on the record's turn word, which a permanent record never reads as a turn)
// and, once the record is spent, on the build (build.convC); like Oath of
// Nissa's any-colour conversion (mana_convertcreature.go) it only widens a
// cast the floating pool pays, so the offer gate passes on convCPoolPays
// beside the plain price and the pool is spent through payConvCPips.

// mayTurnConvC marks a permission record that carries the colourless-mana
// conversion: mayPlay.turn's bit 24 (a permanent grant leaves the word's turn
// number, bits 0-15, unread; mayHeld packs object and version below bit 24).
const mayTurnConvC mayWord = 1 << 24

// useMayConvC: some program grants a play permission carrying the
// colourless-mana conversion (kop.MayPlayConvC).
var useMayConvC = newGenUse(func(t *kop.Table) bool {
	for i := range t.Cards {
		for j := range t.Cards[i].Abilities {
			for _, in := range t.Cards[i].Abilities[j].Prog {
				if in.Op == kop.OpMayPlay && in.C&kop.MayPlayConvC != 0 {
					return true
				}
			}
		}
	}
	return false
})

// convCMark is the record bit an OpMayPlay with C carries (0 for none).
func convCMark(c int16) mayWord {
	if c&kop.MayPlayConvC != 0 {
		return mayTurnConvC
	}
	return 0
}

// mayConvC reports whether p's cast of o runs through a live permission
// record carrying the colourless-mana conversion: the first record
// spendMayRecord would spend.
func (s *State) mayConvC(k *prep, p uint8, o Obj) bool {
	if k.gen == nil || !k.gen.uses.has(useMayConvC) || o == NoObj {
		return false
	}
	for i := 0; i < int(s.g.nmay); i++ {
		r := *s.mayAt(i)
		if r.obj != o || r.ctrl != p || !(r.follows() || r.ver == s.objs[o].ver) ||
			ownWalkerRecord(r) || s.mayLimitSpent(r) || k.gen.anyMayWhileSrc && s.maySrcDead(r) {
			continue
		}
		return r.turn&mayTurnConvC != 0
	}
	return false
}

// convCCast reports whether p's cast of o pays under the colourless-mana
// conversion: the build already spent the record (build.convC), or the
// record that would permit the offer carries it.
func (s *State) convCCast(k *prep, p uint8, o Obj) bool {
	if k.gen == nil || !k.gen.uses.has(useMayConvC) {
		return false
	}
	if b := s.bld(); s.buildLive() && b.e.kind == seSpell && b.e.obj == o && b.e.ctrl == p {
		return b.convC
	}
	return s.mayConvC(k, p, o)
}

// convCCover is cost with each coloured pip the pool holds its own colour for
// kept, and the rest of that colour's pips turned into {C} pips: the pool
// pays the result exactly when it pays cost under the conversion (a coloured
// pip takes its own colour first, else {C}). A cost the conversion does not
// price (hybrid, Phyrexian, snow, X) reports false.
func (s *State) convCCover(p uint8, cost kop.ManaCost) (kop.ManaCost, bool) {
	if cost.X != 0 || cost.XPip != 0 || cost.Snow != 0 || cost.Phyrexian() || cost.Hyb != ([5]kop.ColorMask{}) {
		return cost, false
	}
	pl := &s.pl[SeatIx(p)]
	for pip := 0; pip < kop.C; pip++ {
		if short := int(cost.Pips[pip]) - int(pl.pool[pip]); short > 0 {
			cost.Pips[pip] -= uint8(short)
			cost.Pips[kop.C] += uint8(short)
		}
	}
	return cost, true
}

// convCPoolPays reports whether p's floating pool alone pays cost under the
// colourless-mana conversion (convCCast): a coloured pip takes its own colour,
// else a {C}; {C} and the generic cost as printed. gorge's planner funds the
// printed pips (its ConvRider relaxes the AnyType->AnyType set alone), so the
// conversion widens an offer only through the pool (convPoolPays).
func (s *State) convCPoolPays(k *prep, p uint8, o Obj, cost *kop.ManaCost) bool {
	if !s.convCCast(k, p, o) {
		return false
	}
	c, ok := s.convCCover(p, *cost)
	return ok && s.poolPays(p, &c)
}

// convCOpen reports whether p's cast of o may tap sources for {C} to spend as
// another colour. It is for the games bots and people play (Config.PlanFees or
// Config.OfferAll), where a seat can't float the {C} first; the recorded games
// keep the reference engine's menu.
func (s *State) convCOpen(k *prep, p uint8, o Obj) bool {
	return !DebugConvCNoSources && (s.planFees() || s.offerAll(p)) && s.convCCast(k, p, o)
}

// convCEach calls f with cost and then with each way to turn some of its
// coloured, hybrid and Phyrexian pips into {C} pips, the fewest first, until f
// reports true. A cost with other flexible pips is passed as it is.
func convCEach(cost kop.ManaCost, f func(kop.ManaCost) bool) bool {
	if f(cost) {
		return true
	}
	if cost.XPip != 0 || cost.Snow != 0 || cost.Hyb[0] == kop.HybTwobrid && !cost.Phyrexian() {
		return false
	}
	most := 0
	for pip := 0; pip < kop.C; pip++ {
		most += int(cost.Pips[pip])
	}
	phy := cost.TbN()
	for i := 0; phy == 0 && i < len(cost.Hyb) && cost.Hyb[i] != 0; i++ {
		most++
	}
	most += phy
	var try func(v kop.ManaCost, from, move int) bool
	try = func(v kop.ManaCost, from, move int) bool {
		if move == 0 {
			return f(v)
		}
		for pip := from; pip < kop.C; pip++ {
			if v.Pips[pip] == 0 {
				continue
			}
			w := v
			w.Pips[pip]--
			w.Pips[kop.C]++
			if try(w, pip, move-1) {
				return true
			}
		}
		for i := max(from-kop.C, 0); i < v.TbN(); i++ {
			w := v.DropTb(i)
			w.Pips[kop.C]++
			if try(w, kop.C+i, move-1) {
				return true
			}
		}
		for i := max(from-kop.C, 0); phy == 0 && i < len(v.Hyb) && v.Hyb[i] != 0; i++ {
			w := v
			copy(w.Hyb[i:], v.Hyb[i+1:])
			w.Hyb[len(w.Hyb)-1] = 0
			w.Pips[kop.C]++
			if try(w, kop.C+i, move-1) {
				return true
			}
		}
		return false
	}
	for move := 1; move <= most; move++ {
		if try(cost, 0, move) {
			return true
		}
	}
	return false
}

// convCFit is cost as p's pool and untapped sources pay it under the
// conversion, an {X} at 0. false: no conversion, or no such payment.
func (s *State) convCFit(k *prep, p uint8, c CardID, o Obj, cost kop.ManaCost) (kop.ManaCost, bool) {
	return s.convCFitAs(k, p, c, o, s.restrOriginOfObj(o), cost)
}

// convCFitAs is convCFit for a cast whose mana restrictions read og: a bestowed
// cast is an Aura spell, no creature spell (CR 702.103b, 106.6).
func (s *State) convCFitAs(k *prep, p uint8, c CardID, o Obj, og restrOrigin, cost kop.ManaCost) (kop.ManaCost, bool) {
	if !s.convCOpen(k, p, o) {
		return cost, false
	}
	var av avail
	s.availFor(k, p, &av)
	fit := cost
	ok := convCEach(cost, func(v kop.ManaCost) bool {
		fit = v
		return s.castAffordsR(k, p, c, og, &v, &av)
	})
	return fit, ok
}

// convCOffers is convAnyPoolPays with the untapped sources counted too.
func (s *State) convCOffers(k *prep, p uint8, c CardID, o Obj, cost *kop.ManaCost) bool {
	if s.convAnyPoolPays(k, p, o, cost) {
		return true
	}
	_, ok := s.convCFit(k, p, c, o, *cost)
	return ok
}

// convCMostX is cost, which holds the {X} being asked, with the pips turned
// into {C} pips that leave the largest X payable from av.
func (s *State) convCMostX(k *prep, e *stackEntry, cost kop.ManaCost, av *avail) kop.ManaCost {
	if e.kind != seSpell || cost.X == 0 || !s.bld().convC {
		return cost
	}
	best, most := cost, -1
	convCEach(cost, func(v kop.ManaCost) bool {
		if x := av.maxX(&v, pipMaskOf(&v)); x > most {
			best, most = v, x
		}
		return false
	})
	return best
}

// convCFace reports whether av pays r, the cost with a Phyrexian pip announced as
// its colour, with some of its pips paid in {C}.
func (s *State) convCFace(k *prep, e *stackEntry, r kop.ManaCost, av *avail, x int) bool {
	return e.kind == seSpell && s.bld().convC && s.convCOpen(k, e.ctrl, e.obj) && convCEach(r, func(v kop.ManaCost) bool {
		return s.faceReachable(k, e.ctrl, av, &v, x)
	})
}

// convCPip reports whether av pays r, the cost with a hybrid pip announced as one
// of its colours, with some of its pips paid in {C}: a {G/U} pip may be announced
// as blue with only {C} to pay it (CR 601.2b, 609.4b).
func (s *State) convCPip(k *prep, e *stackEntry, r kop.ManaCost, av *avail) bool {
	return e.kind == seSpell && s.bld().convC && convCEach(r, func(v kop.ManaCost) bool {
		return s.faceReachable(k, e.ctrl, av, &v, 0)
	})
}

// convCPays taps the sources for the cast being built when it carries the
// conversion, and reports whether they and the pool pay cost; the pool is then
// spent through payConvCPips.
func (s *State) convCPays(k *prep, e *stackEntry, cost kop.ManaCost) bool {
	if !s.bld().convC || !s.convCOpen(k, e.ctrl, e.obj) {
		return false
	}
	c := xFolded(cost, int(e.x))
	if s.convCPoolPays(k, e.ctrl, e.obj, &c) {
		return true
	}
	return convCEach(s.restrAdmShortCost(k, e, c), func(v kop.ManaCost) bool {
		return s.tapForTry(k, e.ctrl, &v, 0, e.obj, false)
	})
}

// convCFloating is cost as the window has to fund it for a cast under the
// conversion: a coloured pip the pool lacks its colour for takes a floating {C}
// (Wildwood Scourge's {G} beside {C}{C}{C}, a Snow-Covered Wastes paying for X).
func (s *State) convCFloating(p uint8, cost kop.ManaCost) kop.ManaCost {
	if !s.bld().convC {
		return cost
	}
	pl := &s.pl[SeatIx(p)]
	free := int(pl.pool[kop.C]) - int(cost.Pips[kop.C])
	for pip := 0; pip < kop.C; pip++ {
		n := min(int(cost.Pips[pip])-int(pl.pool[pip]), free)
		if n > 0 {
			cost.Pips[pip] -= uint8(n)
			cost.Pips[kop.C] += uint8(n)
			free -= n
		}
	}
	return cost
}

// DebugConvCNoSources is the mutation switch: only floating {C} converts.
var DebugConvCNoSources bool

// payConvCPips spends the pool for a cast under the colourless-mana
// conversion: each coloured pip, in W U B R G order, takes its own colour
// first and else a {C} (gorge pay.ResolveManaWith under a Conv wild for {C}),
// while a {C} pip and the generic cost are left to the plain spend. It
// returns what is left of cost.
//
//go:noinline
func (s *State) payConvCPips(k *prep, p uint8, cost kop.ManaCost) kop.ManaCost {
	b := s.bld()
	pl := &s.pl[p]
	for pip := 0; pip < kop.C; pip++ {
		for ; cost.Pips[pip] > 0; cost.Pips[pip]-- {
			c := pip
			if pl.pool[c] == 0 {
				c = kop.C
				if pl.pool[c] == 0 {
					return cost // (no unit left: the plain spend reports it)
				}
			}
			pl.pool[c]--
			if k.gen.anyColSpent && c != kop.C {
				b.e.spc = spcAdd(b.e.spc, c, 1)
			} else if k.gen.anyColSpent {
				s.spentCAdd(1) // a {C} that pays another pip was still spent (CR 609.4b; kw_adamantcolorless.go)
			}
		}
	}
	return cost
}

// convCRoute reports whether the cast being built pays through the
// conversion's pool route: it carries the conversion (build.convC), the plain
// price is out of reach of the pool and the untapped sources, and the pool
// alone pays under the conversion (the plan gorge would have funded, as
// convRouteFlag's). The payment then taps nothing; the charge spends the pool
// through payConvCPips. cost is the build's cost with the announced x not yet
// folded.
func (s *State) convCRoute(k *prep, cost kop.ManaCost, x int) bool {
	if k.gen == nil || !k.gen.uses.has(useMayConvC) || s.ctl != ctlBuild || !s.bld().convC {
		return false
	}
	e := &s.bld().e
	if e.kind != seSpell {
		return false
	}
	c := xFolded(cost, x)
	if !s.convCPoolPays(k, e.ctrl, e.obj, &c) {
		return false
	}
	if s.bld().bfl&bflLowered != 0 || s.planFees() {
		return true // no plan was funded: what floats pays, and no further land is tapped (CR 601.2g-h, 609.4b)
	}
	var av avail
	s.availFor(k, e.ctrl, &av)
	return !av.affords(&c, pipMaskOf(&c), 0)
}
