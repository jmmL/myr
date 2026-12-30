package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// The rules let a player tap any of their sources for a spell (CR 601.2g), and a payment nobody is asked about should not cost
// life that another one saves. The planner sees to that. The payment window doesn't: it takes the sources in battlefield order, as
// the reference engine's does, and killed a player at 1 life with Cephalid Coliseum before a free Forest.

// DebugWindowSpendsLife keeps the window's battlefield order whatever it costs (mutation tests).
var DebugWindowSpendsLife bool

// spareNodes bounds sparePlanLife's search: a search bot pays for a cast many times over. 400 took 0.27 s for one cast with three
// filters at 1 life, 40 took 0.02 s and found as much.
const spareNodes = 40

// windowSpareLife looks at what the window that is about to open would cost in life, where games are played and not compared with
// gorge (Config.PlanFees). If the planner pays the same cost for less, or the window can't, its sources are tapped and the window finds the cost paid.
// walk runs the window, and reports whether it pays.
//
//go:noinline
func (s *State) windowSpareLife(k *prep, p uint8, cost *kop.ManaCost, anyColor bool, walk func(*State) bool) {
	if DebugWindowSpendsLife || !s.planFees() || !s.painSourceOpen(k, p) || s.windowWalkSettled(k, p, cost, anyColor) {
		return
	}
	t := s.fork()
	defer s.unfork()
	ok := walk(t)
	left := t.pl[SeatIx(p)].life
	if ok && left >= s.pl[SeatIx(p)].life {
		return
	}
	if !ok {
		left = 0 // the walk can waste a source on a filter and not pay at all
	}
	kept := t.ctrlM[SeatIx(p)].count()
	t.CopyFrom(s)
	var owed kop.ManaCost
	t.windowOwedCost(k, p, cost, &owed)
	exclude := NoObj
	if t.buildLive() {
		exclude = t.bld().e.obj
	}
	if t.tapForTry(k, p, &owed, 0, exclude, anyColor) && t.pl[SeatIx(p)].life > left && t.g.stalled == s.g.stalled &&
		!t.manaAskWaiting() && t.windowWalkSettled(k, p, cost, anyColor) &&
		(int(left) <= s.buildLifeOwed(k, p) || t.ctrlM[SeatIx(p)].count() >= kept) { // (a Treasure is worth more than some of the life, not all)
		s.CopyFrom(t)
	}
}

// painSourceOpen: p has a source that takes life or deals damage for mana and could still be used.
func (s *State) painSourceOpen(k *prep, p uint8) bool {
	for m := s.ctrlM[SeatIx(p)].and(s.occ); m.any(); m = m.rest() {
		if pc := s.manaPCAt(k, m.first()); pc.painCol != 0 && (s.perms[m.first()].flags&pfTapped == 0 || lifeOnlyPain(pc)) {
			return true
		}
	}
	return false
}

// sparePlanLife looks at whether the planner's payment would take the last life, with the life the play's own cost still takes. If
// so, a payment the planner doesn't look for is: with filters ("{1}: Add one mana of any color"), counters or energy. When there is
// one its mana floats and sparePlanLife reports true. While life is left the plan stands: such a payment costs sources instead.
//
//go:noinline
func (s *State) sparePlanLife(k *prep, p uint8, cost *kop.ManaCost, x int, exclude Obj, anyColor bool, pk *planner) bool {
	if DebugWindowSpendsLife || pk.noSpare || pk.dry || pk.first || pk.only || pk.kept.any() || anyColor || !s.planFees() ||
		k.gen == nil || !k.gen.anyFilt && !k.ctrMana || !s.painSourceOpen(k, p) {
		return false
	}
	owed := s.buildLifeOwed(k, p)
	living := int(s.pl[SeatIx(p)].life) - owed
	if living <= 0 || living > s.painOpen(k, p) {
		return false // it dies whatever pays, or can't
	}
	try := *pk
	try.dry, try.try = true, true
	s.planTiered(k, p, &try, exclude)
	if !try.found || try.bestPain() < living {
		return false
	}
	t := s.fork()
	defer s.unfork()
	fs := feeSearch{k: k, p: p, cost: cost.AtX(x), life: s.pl[SeatIx(p)].life, least: int16(owed + 1), stalled: s.g.stalled, nodes: spareNodes}
	if !fs.filters(t) && !fs.counters(t, 0, feeCounters) || t.ctrlM[SeatIx(p)] != s.ctrlM[SeatIx(p)] && s.owesSacrifice(k) {
		return false // (what it sacrificed for mana may be what the cost still asks for)
	}
	s.CopyFrom(t)
	pk.found, pk.bestN = true, 0
	return true
}

// planKillsPayer: play a's only plan from the pool and the planner's own sources takes p's last life with their damage. gorge then
// looks for a prefix through the sources its planner doesn't price (Springleaf Drum, a granted ability) that leaves some, and pays
// the deadly plan only when there is none (rules planKillsPayer). {X} counts as 0.
//
//go:noinline
func (s *State) planKillsPayer(k *prep, a Action, p uint8) bool {
	if !k.painMana || DebugPrefixSpendsLife || a.Kind() == AkActivate && !s.planFees() {
		return false // (gorge lists an ability its planner pays for as it is, and looks no further)
	}
	life := int(s.pl[SeatIx(p)].life)
	if life <= 0 || life > s.painOpen(k, p) {
		return false
	}
	cost, ex, _, ok := s.grantPlayCost(k, p, a, true)
	if ok && a.Kind() == AkCast && a.Mode() == 0 && a.Target() == 0 && !s.planFees() && k.cards[s.objs[Obj(a.Source())].card].cost.Phyrexian() {
		// gorge plans the half without the pips, and asks for those later (phyHalfPlanned)
		cost, ok = s.plannedCastCost(k, p, Obj(a.Source()), 0)
	}
	if !ok {
		return false
	}
	if cost.Hyb[0] != 0 {
		if cost = s.spareWitness(k, p, cost); cost.Hyb[0] != 0 {
			return false // nothing the planner lists pays it
		}
	}
	exclude := NoObj
	if ex != NoSlot {
		exclude = s.perms[ex].obj
	}
	var pk planner
	pk.dry, pk.try, pk.noGrant = true, true, true
	s.tapNeed(&pk, p, &cost, 0, false)
	if pk.needT == 0 {
		return false
	}
	s.planTiered(k, p, &pk, exclude)
	return pk.found && pk.lethal && pk.bestPain() >= life
}

// spareWitness is cost with its hybrid, twobrid and Phyrexian pips resolved as gorge's planner resolves them, but as the floating
// mana pays them when it does: the play is then offered, and nothing planned.
func (s *State) spareWitness(k *prep, p uint8, cost kop.ManaCost) kop.ManaCost {
	var av avail
	if cost.Phyrexian() {
		s.availFor(k, p, &av)
		return av.phyWitnessAt(cost, s.payLife(k, p)) // the pips its life can't pay are mana (CR 119.4)
	}
	resolve := func(av *avail) kop.ManaCost {
		if cost.Hyb[0] == kop.HybTwobrid {
			return av.hybWitnessTb(cost, 0, false)
		}
		return av.hybWitness(cost, 0)
	}
	s.availPool(p, &av)
	if r := resolve(&av); r.Hyb[0] == 0 {
		return r
	}
	av = avail{}
	s.availFor(k, p, &av)
	return resolve(&av)
}

// leafKills: grant-search leaf t's payment would kill the payer, and the search looks on for one that doesn't.
func (g *grantSrch) leafKills(t *State) bool {
	if g.spendLife || !g.d.hasPlay || !t.planKillsPayer(g.k, g.d.play, g.p) {
		return false
	}
	g.killed = true
	return true
}

// spareRun is the state of scriptPrefix's first run: on while it lasts, killed once a payment was refused, found once a script was
// accepted.
type spareRun struct{ on, killed, found bool }

// scriptPrefix taps the sources play a's script needs before it is made. While the payer has life to lose to its sources, a script
// that leaves it alive is looked for first, and any script only when there is none: spending the last life is legal (CR 704.3).
func (s *State) scriptPrefix(k *prep, a Action, p uint8) {
	if !k.painMana || DebugPrefixSpendsLife || int(s.pl[SeatIx(p)].life) > s.painOpen(k, p) || s.pool != nil && s.pool.spare.on {
		s.scriptPrefixRun(k, a, p)
		return
	}
	s.scriptPrefixSpare(k, a, p)
}

//go:noinline
func (s *State) scriptPrefixSpare(k *prep, a Action, p uint8) {
	saved := s.fork()
	defer s.unfork()
	f := s.pool
	passed, rests := f.payPassed, f.payRests
	f.spare = spareRun{on: true}
	s.scriptPrefixRun(k, a, p)
	r := f.spare
	f.spare = spareRun{}
	if r.found || !r.killed {
		return
	}
	s.CopyFrom(saved)
	f.payPassed, f.payRests = passed, rests
	if !s.planKillsPayer(k, a, p) { // (else the planner pays, with no script)
		s.scriptPrefixRun(k, a, p)
	}
}

// gateSpends: the planner pays for play a without a script, but with the payer's last life, and scriptPrefix is looking for better.
func (s *State) gateSpends(k *prep, a Action, p uint8) bool {
	if s.pool == nil || !s.pool.spare.on || !s.planKillsPayer(k, a, p) {
		return false
	}
	s.pool.spare.killed = true
	return true
}

// leafSpends is gateSpends for a node of the script searches; a node that passes is the script.
func (s *State) leafSpends(k *prep, a Action, p uint8) bool {
	if s.pool == nil || !s.pool.spare.on {
		return false
	}
	if s.gateSpends(k, a, p) {
		return true
	}
	s.pool.spare.found = true
	return false
}

// DebugPrefixSpendsLife pays a deadly plan whatever else could pay (mutation tests).
var DebugPrefixSpendsLife bool

// painOpen is the most life p's sources could take.
func (s *State) painOpen(k *prep, p uint8) (n int) {
	for m := s.ctrlM[SeatIx(p)].and(s.occ); m.any(); m = m.rest() {
		if pc := s.manaPCAt(k, m.first()); pc.painCol != 0 {
			n += int(pc.painN)
		}
	}
	return n
}

// owesSacrifice: the play being built sacrifices something for its cost.
func (s *State) owesSacrifice(k *prep) bool {
	if !s.buildLive() {
		return false
	}
	pc := s.buildPickCost(k)
	return pc != nil && pc.Flags&kop.CostSac != 0
}

// bestPain is the life the plan found costs.
func (pk *planner) bestPain() (n int) {
	for _, ty := range pk.bestTy[:pk.bestN] {
		n += int(pk.types[ty].pain)
	}
	return n
}
