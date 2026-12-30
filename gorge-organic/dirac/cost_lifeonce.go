package dirac

import (
	"math/bits"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// One life total pays for everything a cast or activation takes: the damage or
// life of its mana abilities first (CR 601.2g), then the total cost's life
// (601.2h), and a player can't pay more life than they have (119.4). The parts
// are priced in different places, so each asks here what the others take.

// DebugLifeSpentTwice prices each part against the whole life total (mutation
// tests).
var DebugLifeSpentTwice bool

// oneLife reports whether the pips and an announced X share the life total with
// the other parts: where bots and people play (Config.PlanFees). The recorded
// lockstep games keep the reference engine's answer, which prices them apart.
func (s *State) oneLife() bool { return s.planFees() && !DebugLifeSpentTwice }

// partLifeOwed is the life the build's cost takes beside its pips: a fixed or
// announced "Pay N life" and a raised one.
func (s *State) partLifeOwed(k *prep) int {
	n := 0
	if pc := s.buildPickCost(k); pc != nil && pc.Flags&kop.CostPayLife != 0 {
		if n = lifeCostOwed(pc); n == 0 {
			n = int(s.bld().e.x)
		}
	}
	if k.gen != nil && k.gen.anyRaiseLife {
		n += s.raiseLifeBuilt(k)
	}
	return n
}

// buildLifeOwed is the life the cost p is paying for takes, as far as it is
// announced; 0 when p builds nothing.
func (s *State) buildLifeOwed(k *prep, p uint8) int {
	if DebugLifeSpentTwice || s.ctl != ctlBuild || s.bld().e.kind == seTrigger || SeatIx(s.bld().e.ctrl) != SeatIx(p) {
		return 0
	}
	if !s.oneLife() { // a fixed part alone, as the reference engine's planner counts it
		if pc := s.buildPickCost(k); pc != nil && pc.Flags&kop.CostPayLife != 0 {
			return lifeCostOwed(pc)
		}
		return 0
	}
	n := s.partLifeOwed(k)
	if s.phyBuild(k) || s.hybLifeBuild(k) {
		n += 2 * s.phyLifeAnnounced(k)
	}
	return n
}

// DebugXLifeNoEnergy leaves mana paid for with energy out of that count (mutation tests).
var DebugXLifeNoEnergy bool

// pipLifeLeast is the least life the build's pips take, those announced and
// those still to come: an X paid in life is announced before them (CR 601.2b)
// and leaves them that much.
func (s *State) pipLifeLeast(k *prep) int {
	if !s.oneLife() || !k.phyMana || !s.phyBuild(k) && !s.hybLifeBuild(k) {
		return 0
	}
	said := 2 * s.phyLifeAnnounced(k)
	n := s.buildCost(k).TbN()
	if n == 0 {
		return said
	}
	e := &s.bld().e
	var av avail
	s.availXWindow(k, e.ctrl, &av)
	if !DebugXLifeNoEnergy {
		s.widenPipCtrSecond(k, e.ctrl, &av) // Solar Transformer's {B} for an energy leaves Toxic Deluge the whole life, as the pip question will say
	}
	least := n
	for m := 0; m < 1<<n && least > 0; m++ {
		if l := bits.OnesCount(uint(m)); l < least {
			if r := s.buildCostFaces(k, m&1, m>>1, n-1); s.faceReachable(k, e.ctrl, &av, &r, 0) { // seat-ok: a bit of the face assignment
				least = l
			}
		}
	}
	return said + 2*least
}

// paysBesideLife reports whether p's sources make cost when part takes life
// too: a source's damage must leave that life (Deep Analysis's flashback at 3
// life, with Barbarian Ring for the {1}).
//
//go:noinline
func (s *State) paysBesideLife(k *prep, p uint8, c CardID, o Obj, part *kop.Cost, cost *kop.ManaCost, av *avail) bool {
	if part.Flags&kop.CostPayLife == 0 || DebugLifeSpentTwice {
		return true
	}
	var t avail
	av = s.besideLife(k, p, lifeCostOwed(part), av, &t)
	return s.castAffordsR(k, p, c, s.restrOriginOfObj(o), cost, av)
}

// besideLife is a for a cost that also takes owed life: its painful units, and
// where bots and people play its pips paid with life, leave that much. a
// itself when nothing changes, else a copy in buf.
//
//go:noinline
func (s *State) besideLife(k *prep, p uint8, owed int, a, buf *avail) *avail {
	if owed == 0 || DebugLifeSpentTwice || s.g.availX&(availAny|availWin|availWinCol) != 0 {
		return a
	}
	*buf = *a
	left := s.payLife(k, p) - owed
	if s.oneLife() && k.painMana && s.contGrantLive(k) {
		// beside a granted mana ability (Path of Annihilation) painTightAt
		// doesn't count the damage: count the sources again as at the life
		// that may go. Damage from two of them can still take too much; the
		// cast is then reversed (cast.go bsCosts)
		t := s.fork()
		t.pl[SeatIx(p)].life = int16(max(left, 0) + 1)
		t.cfgx |= cfgxDamageOwed
		*buf = avail{}
		t.availFor(k, p, buf)
		s.unfork()
	}
	if buf.pain.on {
		buf.pain.budget, buf.pain.owed = uint8(min(int(buf.pain.budget), max(left, 0))), true
	} else if k.painMana {
		eff := left + 1
		if !s.oneLife() {
			eff = max(eff, 1) // the reference engine offers an ability whose life is short when its mana is there
		}
		s.painTightAt(k, p, buf, eff, true)
	}
	if s.oneLife() {
		buf.life = int16(max(left, 0))
	}
	return buf
}

// windowOverspendsLife reports whether the window a cast without a plan pays
// through would deal so much damage that the life its cost takes can't be paid
// (CR 119.4): two Cephalid Coliseums for Deep Analysis's flashback at 4 life.
//
//go:noinline
func (s *State) windowOverspendsLife(k *prep, e *stackEntry, anyColor bool) bool {
	if !s.bld().noPlan && s.bld().bfl&bflLowered == 0 || !k.painMana || !s.oneLife() {
		return false
	}
	owed := s.buildLifeOwed(k, e.ctrl) // the pips paid with life too (K'rrik)
	if owed == 0 {
		return false
	}
	t := s.fork()
	defer s.unfork()
	xc := xFolded(t.buildCost(k), int(e.x))
	ok := t.loweredWindowOK(k, e.ctrl, &xc, e.flags&sfAnyMana != 0, anyColor, false)
	return ok && !t.winPaused() && t.payLife(k, e.ctrl) < owed
}

// lifeShort: p can't pay n life. No life can always be paid, whatever the total is (CR 119.4b): Toxic Deluge with X = 0 after two
// Barbarian Rings at 1 life. The recorded lockstep games keep the reference engine's answer.
func (s *State) lifeShort(k *prep, p uint8, n int) bool {
	return (n > 0 || !s.oneLife()) && s.payLife(k, p) < n
}
