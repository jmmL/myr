package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
)

const extortBear = "Name:Extort Bear\nManaCost:2\nTypes:Creature Bear\nPT:2/2\nK:Extort\nOracle:x\n"

// extortAsk casts a free spell beside an extort creature and passes to the
// first payment ask of the trigger's {W/B}.
func extortAsk(t *testing.T, setup func(e *Engine)) (*Engine, *decision.Decision) {
	t.Helper()
	e := handEngineTokens(t, card(t, "Name:Free\nManaCost:0\nTypes:Sorcery\nA:SP$ GainLife | LifeAmount$ 0\nOracle:x\n"))
	onBoard(t, e, 0, extortBear)
	setup(e)
	e.pending = nil
	e.Advance()
	castFirst(t, e, "cast")
	for i := 0; i < 20; i++ {
		d := e.Pending()
		if d == nil {
			t.Fatal("no payment ask")
		}
		if d.Kind != decision.KPriority {
			return e, d
		}
		castFirst(t, e, "pass")
	}
	t.Fatal("no payment ask")
	return nil, nil
}

func payFaceKinds(d *decision.Decision) (out []string) {
	for _, o := range d.Options {
		out = append(out, o.Kind)
	}
	return out
}

func pickKind(t *testing.T, e *Engine, kind string) {
	t.Helper()
	for _, o := range e.Pending().Options {
		if o.Kind == kind {
			submitChoices(t, e, o.Index)
			return
		}
	}
	t.Fatalf("no %s in %v", kind, payFaceKinds(e.Pending()))
}

func swampFor(t *testing.T, e *Engine) state.ObjID {
	return onBoard(t, e, 0, "Name:Swamp\nTypes:Basic Land Swamp\nOracle:x\n")
}

// TestExtortPaidFromAnUntappedSwamp: the player asked to pay {W/B} while the
// trigger resolves may activate mana abilities (CR 605.3a). Only the half the
// Swamp makes is offered; with nothing to pay it, "don't pay" is all there is.
func TestExtortPaidFromAnUntappedSwamp(t *testing.T) {
	var swamp state.ObjID
	e, d := extortAsk(t, func(e *Engine) { swamp = swampFor(t, e) })
	if k := payFaceKinds(d); len(k) != 1 || k[0] != "pay_B" {
		t.Fatalf("pip faces %v, want pay_B alone", k)
	}
	l0, l1 := e.G.Players[0].Life, e.G.Players[1].Life
	pickKind(t, e, "pay_B")
	pickKind(t, e, "trigger_cost_pay")
	if !e.G.Obj(swamp).Tapped || e.G.Players[0].Life != l0+1 || e.G.Players[1].Life != l1-1 {
		t.Fatalf("Swamp tapped %v, life %d and %d, want the drain", e.G.Obj(swamp).Tapped, e.G.Players[0].Life, e.G.Players[1].Life)
	}
	_, d = extortAsk(t, func(*Engine) {})
	if k := payFaceKinds(d); len(k) != 1 || k[0] != "trigger_cost_decline" {
		t.Fatalf("with no mana: %v, want the decline alone", k)
	}
}

// TestExtortBesideKrrik: choosing {B} for {W/B}, K'rrik's controller may pay 2
// life for it (his ruling of 2019-08-23), a Swamp untapped or not; below 2
// life they can't (CR 119.4).
func TestExtortBesideKrrik(t *testing.T) {
	krrik := corpusAlternativeCard(t, "K'rrik, Son of Yawgmoth")
	put := func(t *testing.T, e *Engine, c *cards.Card) {
		o := e.G.AddObject(c, 0)
		o.Zone = state.ZBattlefield
		e.G.SetZone(state.ZBattlefield, 0, append(e.G.Zone(state.ZBattlefield, 0), o.ID))
	}
	var swamp state.ObjID
	e, _ := extortAsk(t, func(e *Engine) { put(t, e, krrik); swamp = swampFor(t, e) })
	l0, l1 := e.G.Players[0].Life, e.G.Players[1].Life
	pickKind(t, e, "pay_B")
	if k := payFaceKinds(e.Pending()); len(k) != 2 || k[0] != "pay_B" || k[1] != "pay_life" {
		t.Fatalf("{B/P} faces %v", k)
	}
	pickKind(t, e, "pay_life")
	pickKind(t, e, "trigger_cost_pay")
	if e.G.Obj(swamp).Tapped || e.G.Players[0].Life != l0-1 || e.G.Players[1].Life != l1-1 {
		t.Fatalf("Swamp tapped %v, life %d and %d, want -2+1 and -1", e.G.Obj(swamp).Tapped, e.G.Players[0].Life, e.G.Players[1].Life)
	}
	_, d := extortAsk(t, func(e *Engine) { put(t, e, krrik); e.G.Players[0].Life = 1 })
	if k := payFaceKinds(d); len(k) != 1 || k[0] != "trigger_cost_decline" {
		t.Fatalf("at 1 life: %v, want the decline alone", k)
	}
}

// TestExtortPipIgnoresRestrictedMana: Extort's {W/B} (CR 702.101a) is paid
// during a triggered ability's resolution, neither a spell cast nor an
// activation, so mana restricted to those (CR 106.6) cannot pay it.
func TestExtortPipIgnoresRestrictedMana(t *testing.T) {
	for _, tc := range []struct {
		valid string
		pool  int32
		want  string
	}{{"Spell.Creature", 1, "trigger_cost_decline"}, {"", 1, "pay_W"}, {"Spell.Creature", 2, "pay_W"}} {
		_, d := extortAsk(t, func(e *Engine) {
			pl := &e.G.Players[0]
			pl.Pool[state.MW] = tc.pool
			pl.RestrictedMana = []state.ManaRestriction{{Color: "W", Amount: 1, Valid: tc.valid}}
		})
		if k := payFaceKinds(d); len(k) != 1 || k[0] != tc.want {
			t.Errorf("restriction %q, %d floating: %v, want %s", tc.valid, tc.pool, k, tc.want)
		}
	}
}
