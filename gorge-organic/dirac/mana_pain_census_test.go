package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// The census's lethal-guard read (abPainOf/censusPainDrop): a mana ability
// whose own activation pain — the life its cost pays plus the damage its
// rider deals — reaches the payer's life makes no census unit (gorge's
// planner cuts every plan whose summed pain reaches the life,
// pay/search.go), so the per-tap census must not count its production as
// payable mana on any of availPotentialFor's paths. That is the per-activation
// slice; the plan-summed one (a class capped at (life-1)/pain activations) is
// potUnitsAvail's per-unit cap (TestPainCensusSummedCap), and several
// pain-bearing units sharing the budget keep their individual caps (an
// unmodelled over-bound).

// painOnlyScen builds the pose: six untapped Cabal Pits ({T}: Add {B}. Cabal
// Pit deals 1 damage to you — pain-only, fixed {B}), {C}1 {B}1 floats and
// Caligo Skin-Witch in hand (plain {2}{B}{B}, kicked {4}{B}{B}), at life.
func painOnlyScen(t *testing.T, life int16) (*scen, Obj) {
	t.Helper()
	deck := []cardset.Entry{
		{Name: "Cabal Pit", Count: 6},
		{Name: "Caligo Skin-Witch", Count: 1},
		{Name: "Plains", Count: 8},
	}
	sc, id := newSetScenAutopay(t, deck)
	for i := 0; i < 6; i++ {
		sc.perm(id["Cabal Pit"], 0)
	}
	sc.resolveAll(t)
	sc.s.pl[0].pool[kop.C] = 1
	sc.s.pl[0].pool[kop.B] = 1
	sc.s.pl[0].life = life
	if sc.s.pl[0].life != life || sc.s.pl[0].pool[kop.B] != 1 || sc.s.pl[0].pool[kop.C] != 1 {
		t.Fatal("precondition: the pool or the life did not take")
	}
	return sc, sc.hand(id["Caligo Skin-Witch"], 0)
}

// TestPainOnlyCensusKickedCast: each Cabal Pit's 1 damage is an effect, not a cost (CR 120.3, 704.5a), so at 1 life the census
// still counts the six pits and the kicked {4}{B}{B} is offered.
func TestPainOnlyCensusKickedCast(t *testing.T) {
	sc, caligo := painOnlyScen(t, 1)
	if !castModeOffered(sc, caligo, 0) {
		t.Fatal("the plain cast is not offered at life 1")
	}
	if !offeredKickedCast(sc, caligo) {
		t.Fatal("the kicked cast is not offered at life 1")
	}
}

// TestAbPainOfCountsPaidLife: the census's lethal read is the life a mana ability's cost pays (CR 119.4); the damage its rider
// deals bounds nothing (CR 120.3).
func TestAbPainOfCountsPaidLife(t *testing.T) {
	if got := abPainOf(nil); got != 0 {
		t.Fatalf("nil: got %d, want 0", got)
	}
	life := kop.Ability{Kind: kop.AbMana, Cost: kop.Cost{Flags: kop.CostTap | kop.CostPayLife, N: 1}}
	if got := abPainOf(&life); got != 1 {
		t.Fatalf("life only: got %d, want 1", got)
	}
	dmg := kop.Ability{Kind: kop.AbMana, Prog: []kop.Instr{{
		Op: kop.OpDealDamage, Obj: kop.RefController, A: kop.ValueRef{K: kop.VConst, N: 2},
	}}}
	if got := abPainOf(&dmg); got != 0 {
		t.Fatalf("damage only: got %d, want 0", got)
	}
	both := life
	both.Prog = dmg.Prog
	if got := abPainOf(&both); got != 1 {
		t.Fatalf("life + damage: got %d, want 1", got)
	}
}

// TestPainCensusSummedCap: damage bounds no plan (CR 120.3), so two Cabal Pits pay the {B}{B} of the kicked Caligo Skin-Witch
// ({4}{B}{B}) beside four Plains whatever the life.
func TestPainCensusSummedCap(t *testing.T) {
	sc, id := newSetScenAutopay(t, []cardset.Entry{{Name: "Cabal Pit", Count: 2}, {Name: "Caligo Skin-Witch", Count: 1}, {Name: "Plains", Count: 8}})
	for range 2 {
		sc.perm(id["Cabal Pit"], 0)
	}
	for range 4 {
		sc.perm(id["Plains"], 0)
	}
	sc.resolveAll(t)
	caligo := sc.hand(id["Caligo Skin-Witch"], 0)
	for _, life := range []int16{1, 2, 3} {
		if sc.s.pl[0].life = life; !offeredKickedCast(sc, caligo) {
			t.Errorf("the kicked cast is not offered at life %d", life)
		}
	}
}
