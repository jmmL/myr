package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

func putCounters(e *Engine, id state.ObjID, kind string, n int32) {
	e.emit(events.Event{Kind: events.CounterChange, Obj: id, Counter: kind, Amount: n})
}

// TestExaltedCountersTriggerPerCounter: CR 122.1b, 113.2c. Each exalted
// counter is its own instance of exalted: two counters on the lone attacker
// put two triggers on the stack, each +1/+1 as it resolves.
func TestExaltedCountersTriggerPerCounter(t *testing.T) {
	t.Parallel()
	for n := int32(0); n <= 3; n++ {
		e := threeSeatEngine(t)
		bear := onBoardReady(t, e, 0, "Name:Bear\nManaCost:1 G\nTypes:Creature Bear\nPT:2/2\nOracle:x\n")
		if n > 0 {
			putCounters(e, bear, "Exalted", n)
		}
		e.G.Active = 0
		e.G.Step = state.StepDeclareAttackers
		e.askAttackers()
		declareAttackersAt(t, e, [][2]int{{int(bear), batchAttackerOptionIndex(t, e, bear, 1)}})
		flushOrderAsks(t, e)
		if got := len(e.G.Stack); got != int(n) {
			t.Fatalf("%d exalted counters: %d triggers on the stack, want %d", n, got, n)
		}
		for left := int(n) - 1; left >= 0; left-- {
			e.resolveTop()
			if p, want := e.Power(bear), n-int32(left)+2; len(e.G.Stack) != left || p != want {
				t.Fatalf("%d exalted counters: %d triggers left and power %d, want %d and %d", n, len(e.G.Stack), p, left, want)
			}
		}
	}
}

// TestKeywordCounterInstances: removing one of two exalted counters takes one
// instance; a keyword whose duplicates do nothing stays one entry however
// many counters grant it.
func TestKeywordCounterInstances(t *testing.T) {
	t.Parallel()
	e := threeSeatEngine(t)
	bear := onBoardReady(t, e, 0, "Name:Bear\nManaCost:1 G\nTypes:Creature Bear\nPT:2/2\nOracle:x\n")
	putCounters(e, bear, "Exalted", 2)
	putCounters(e, bear, "Flying", 2)
	want := func(exalted, flying int) {
		t.Helper()
		kw := e.Derived(bear).Keywords
		if x, f := countKeyword(kw, "Exalted"), countKeyword(kw, "Flying"); x != exalted || f != flying {
			t.Fatalf("keywords %v: %d exalted and %d flying, want %d and %d", kw, x, f, exalted, flying)
		}
	}
	want(2, 1)
	putCounters(e, bear, "Exalted", -1)
	want(1, 1)
	putCounters(e, bear, "Exalted", -1)
	want(0, 1)
}
