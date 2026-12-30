package dirac

import "testing"

// TestDelayedManyHoldsItsNumbers: the tokens a many-object delayed trigger
// names (trig_delayedmany.go) keep their numbers while it is pending, on the
// stack and resolving, and give them back afterwards.
func TestDelayedManyHoldsItsNumbers(t *testing.T) {
	const second, third, fourth, other = Obj(301), Obj(302), Obj(303), Obj(304)
	carry := func(amt *int16, x, mv *objWord) {
		*amt, *x, *mv = int16(second)+1, objWord(third)+1, objWord(fourth)+1
	}
	check := func(where string, s *State) {
		t.Helper()
		for _, o := range []Obj{second, third, fourth} {
			if !s.objReferenced(o) {
				t.Errorf("%s: token %d's number is free", where, o)
			}
		}
		if s.objReferenced(other) {
			t.Errorf("%s: number %d is held by nothing", where, other)
		}
	}
	var s State
	s.npend = 1
	s.pend[0] = pendingTrig{skw: skwMany, obj: NoObj, trigObj: NoObj}
	carry(&s.pend[0].trigAmt, &s.pend[0].x, &s.pend[0].trigMV)
	check("pending", &s)
	s.npend, s.sp = 0, 1
	s.stack[0] = stackEntry{kind: seTrigger, obj: NoObj, trigObj: NoObj}
	carry(&s.stack[0].trigAmt, &s.stack[0].x, &s.stack[0].trigMV)
	check("stacked", &s)
	s.res.e, s.sp, s.res.active = s.stack[0], 0, true
	check("resolving", &s)
	s.res.active = false
	if s.objReferenced(second) {
		t.Error("resolved: the number is still held")
	}
}
