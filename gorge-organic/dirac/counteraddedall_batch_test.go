package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
	v "github.com/adams-shaun/gorge/dirac/vanilla"
)

// ctrAllScen is a scenario table with one synthetic CounterAddedAll watcher
// (matches every counter event) appended to vanilla's cards.
func ctrAllScen(t *testing.T) (*scen, kop.CardID) {
	t.Helper()
	tbl := *v.Table
	tbl.Cards = append(append([]kop.CardDef{}, v.Table.Cards...), kop.CardDef{
		Name: "Probe Counter Watcher", Types: kop.TCreature, Power: 1, Toughness: 1,
		Abilities: []kop.Ability{{
			Kind: kop.AbTriggered,
			Trig: kop.Trigger{Event: kop.TrigCounterAddedAll, N: kop.TrigNAnyCounter},
		}},
	})
	tbl.Exprs = []kop.Expr{} // force prepareGen: the watcher runs in its hook
	return newScenTable(t, &tbl, Config{}), kop.CardID(len(tbl.Cards) - 1)
}

// TestCounterAddedAllMultiplyPerRecipient: a MultiplyCounter sweep is NOT one
// counter-adding action in gorge (effMultiplyCounter never opens
// beginActionBatch), so two recipients each queue their own CounterAddedAll
// trigger. The old batch marker merged the sweep into one trigger.
func TestCounterAddedAllMultiplyPerRecipient(t *testing.T) {
	sc, watch := ctrAllScen(t)
	s, k := sc.s, sc.k
	sc.perm(watch, 0)
	b1, b2 := sc.perm(v.GrizzlyBears, 0), sc.perm(v.GrizzlyBears, 0)
	// Seed one +1/+1 counter on each recipient, then start a clean queue.
	s.bolsterPut(k, s.objs[b1].slot, int(kop.CtrP1P1), 1)
	s.bolsterPut(k, s.objs[b2].slot, int(kop.CtrP1P1), 1)
	s.npend = 0

	s.doubleCountersAll(k, &kop.Instr{F: 0, C: int16(kop.CtrP1P1)})

	if s.npend != 2 {
		t.Fatalf("multiply sweep queued %d CounterAddedAll triggers, want 2 (one per recipient)", s.npend)
	}
	for i := 0; i < 2; i++ {
		if s.pend[i].trigAmt != 1 {
			t.Errorf("trigger %d amount = %d, want 1", i, s.pend[i].trigAmt)
		}
	}
}

// TestCounterAddedAllSupportTargetsOneAction: gorge's putCounterSupport runs
// inside effPutCounter's action bracket, so support 2 with both targets
// announced is ONE CounterAddedAll trigger whose amount is both counters, and
// a later placement is an action of its own.
func TestCounterAddedAllSupportTargetsOneAction(t *testing.T) {
	sc, watch := ctrAllScen(t)
	s, k := sc.s, sc.k
	sc.perm(watch, 0)
	src := sc.perm(v.GrizzlyBears, 0)
	b1, b2 := sc.perm(v.GrizzlyBears, 0), sc.perm(v.GrizzlyBears, 0)
	k.t.Filters = append(k.t.Filters, kop.Filter{Types: kop.TCreature})
	k.t.Cards[v.GrizzlyBears].Abilities = []kop.Ability{{
		Kind: kop.AbSpell, NTargets: 1,
		Targets: [kop.MaxTargets]kop.TargetSpec{{
			Kind: kop.TgtObject, Filter: kop.FilterID(len(k.t.Filters) - 1), Min: 0, Max: 2,
		}},
	}}
	s.res.e.obj, s.res.e.ctrl, s.res.e.srcVer = src, 0, s.objs[src].ver
	s.res.e.card, s.res.e.ab = v.GrizzlyBears, 0
	s.res.e.tgt[0] = TCode(b1)
	xt := s.xtMut(&s.res.e)
	xt.slot[0], xt.code[0], xt.ver[0] = 0, TCode(b2), s.objs[b2].ver
	xt.n = 1

	sup := kop.Instr{Op: kop.OpSupport, Obj: kop.RefTarget0, A: kop.Const(2), C: int16(kop.CtrP1P1) | 0x1000}
	s.execEachTarget(k, &sup, 0)
	if s.g.ctrCellHit>>1 != 0 {
		t.Fatal("support left the CounterAddedAll batch marker open")
	}
	if s.npend != 1 {
		t.Fatalf("support on two targets queued %d CounterAddedAll triggers, want 1", s.npend)
	}
	if s.pend[0].trigAmt != 2 {
		t.Fatalf("support trigger amount = %d, want 2 (both targets)", s.pend[0].trigAmt)
	}

	s.npend = 0
	s.bolsterPut(k, s.objs[b1].slot, int(kop.CtrP1P1), 1)
	if s.npend != 1 {
		t.Fatalf("a post-support placement queued %d triggers, want 1", s.npend)
	}
}
