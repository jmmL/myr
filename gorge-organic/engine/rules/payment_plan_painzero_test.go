package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
)

// Barbarian Ring's "{T}: Add {R}. Barbarian Ring deals 1 damage to you.": the damage is an effect, not a cost, so the ability may
// be activated at any life total (CR 605.3a, 120.3); 0 life loses at the next state-based check (CR 704.5a). A plan uses another
// source when one exists.
func TestPaymentPlanDamageSourceAtOneLife(t *testing.T) {
	t.Parallel()
	for i, c := range []struct {
		name     string
		mountain bool
		life     int32
		damage   uint32
	}{
		{"the Ring alone at 1 life", false, 1, 1},
		{"the Ring alone at 2 life", false, 2, 1},
		{"the Ring and a Mountain at 1 life", true, 1, 0},
		{"the Ring and a Mountain at 5 life", true, 5, 0},
	} {
		t.Run(c.name, func(t *testing.T) {
			e, _, spell := newFixtureDeck(t, 9350+uint64(i), lrSpell("R"))
			ring := lrCorpus(t, e, "Barbarian Ring")
			want := ring
			if c.mountain {
				want = onBoard(t, e, 0, "Name:Mountain\nTypes:Basic Land Mountain\nOracle:x\n")
			}
			e.G.Players[0].Life = c.life
			got := e.PlanCastPayment(0, paymentCast(spell))
			if got.Plan == nil || len(got.Plan.Activations) != 1 || got.Plan.Activations[0].Source != want {
				t.Fatalf("plan = %#v (reason %q), want source %d", got.Plan, got.Reason, want)
			}
			cons := got.Plan.Activations[0].Consequence
			if (cons == nil) != (c.damage == 0) || cons != nil && cons.Damage != c.damage {
				t.Fatalf("consequence = %+v, want %d damage", cons, c.damage)
			}
			if err := e.ValidateCastPayment(0, paymentCast(spell), *got.Plan); err != nil {
				t.Fatalf("validate: %v", err)
			}
			d := e.Pending()
			d.PaymentActions = e.PaymentActionsForPriority(0, d.Seq)
			a := paymentPlanActionFor(t, d, spell)
			in := decision.Intent{Seq: d.Seq, Player: 0, Payment: &decision.PaymentSelection{ActionID: a.ID, Plan: a.Plans[0]}}
			if err := e.Submit(in); err != nil {
				t.Fatalf("submit: %v", err)
			}
			if got := e.G.Players[0].Life; got != c.life-int32(c.damage) {
				t.Fatalf("life %d, want %d", got, c.life-int32(c.damage))
			}
			if lost := e.G.Players[0].Lost; lost != (c.life-int32(c.damage) <= 0) {
				t.Fatalf("lost %v at %d life", lost, e.G.Players[0].Life)
			}
		})
	}
}

// At 2 life Mana Confluence's "Pay 1 life" is paid before Barbarian Ring's damage takes the last point (CR 119.4, 601.2g).
func TestPaymentPlanPaidLifeBeforeLethalDamage(t *testing.T) {
	t.Parallel()
	e, _, spell := newFixtureDeck(t, 9360, lrSpell("1 R"))
	ring := lrCorpus(t, e, "Barbarian Ring")
	confluence := lrCorpus(t, e, "Mana Confluence")
	e.G.Players[0].Life = 2
	d := e.Pending()
	d.PaymentActions = e.PaymentActionsForPriority(0, d.Seq)
	a := paymentPlanActionFor(t, d, spell)
	acts := a.Plans[0].Activations
	if len(acts) != 2 || acts[0].Source != confluence || acts[1].Source != ring {
		t.Fatalf("plan = %s, want the Confluence then the Ring", lrPlanString(acts))
	}
	if err := e.Submit(decision.Intent{Seq: d.Seq, Player: 0, Payment: &decision.PaymentSelection{ActionID: a.ID, Plan: a.Plans[0]}}); err != nil {
		t.Fatal(err)
	}
	if p := e.G.Players[0]; p.Life != 0 || !p.Lost || e.G.Obj(spell).Zone == state.ZHand {
		t.Fatalf("life %d lost %v, spell in %v", p.Life, p.Lost, e.G.Obj(spell).Zone)
	}
}
