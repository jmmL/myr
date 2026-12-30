package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
)

// The life a cost asks for by itself is not there for its Phyrexian pips (CR
// 119.4): Timeline Culler's warp ({B} and 2 life) under K'rrik at 3 life has to
// plan its {B} as mana, and at 4 life may leave it to life.
func TestPhyrexianPlanKeepsTheCostsOwnLife(t *testing.T) {
	t.Parallel()
	for _, tc := range []struct {
		life, own int32
		black     int32 // {B} planned as mana
	}{{3, 2, 1}, {4, 2, 0}, {3, 0, 0}, {1, 0, 1}, {0, 2, 1}} {
		c := Cost{Life: tc.own, Phyrexian: []byte{'B'}}
		var got int32
		potentialPhyrexianPlan(c, tc.life, func(c Cost) PaymentPlanOutcome {
			got = c.Colored[state.ManaIndex('B')]
			return PaymentPlanOutcome{Plan: &decision.PaymentPlan{}}
		})
		if got != tc.black {
			t.Errorf("life %d, cost's own life %d: %d {B} planned as mana, want %d", tc.life, tc.own, got, tc.black)
		}
	}
}

// Announcing a spell's {B} as mana settles that spell's pips, not the {B} a
// mana ability activated during the payment asks for (CR 601.2g, 605.3a): Blood
// Celebrant's fee may still be paid with K'rrik's 2 life.
func TestKrrikPaysAManaAbilitysFeeAfterTheAnnouncement(t *testing.T) {
	t.Parallel()
	e, _ := krrikEngine(t)
	e.G.Players[0].Life = 20
	e.G.Players[0].Pool = state.Mana{}
	o := e.G.AddObject(corpusAlternativeCard(t, "Blood Celebrant"), 0)
	e.G.SetZone(state.ZBattlefield, 0, append(e.G.Zone(state.ZBattlefield, 0), o.ID))
	o.Zone = state.ZBattlefield
	e.cast = &pendingCast{player: 0, blackAnnounced: true}
	if asEval(e).PayLifeInsteadOfB(0) {
		t.Fatal("the announced spell's own pips are not settled")
	}
	ma := o.Face().Abilities[0]
	cc := e.manaAbilityCC(0, o.ID, ma)
	if !e.manaCostPayable(0, o, o.ID, cc, nil) {
		t.Fatal("the fee is not payable with life")
	}
	if !e.payManaAbilityMana(0, o.ID, cc) {
		t.Fatal("the fee was not paid")
	}
	if got := e.G.Players[0].Life; got != 17 {
		t.Errorf("life %d, want 17: 1 for the ability, 2 for its {B}", got)
	}
	e.G.Players[0].Life = 2
	if e.manaCostPayable(0, o, o.ID, cc, nil) {
		t.Error("the fee is payable at 2 life: it needs 3")
	}
}
