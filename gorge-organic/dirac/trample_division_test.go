package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
	v "github.com/adams-shaun/gorge/dirac/vanilla"
)

func TestTrampleDivisionSplitMath(t *testing.T) {
	lethal := []uint8{2, 2}
	if got := TrampleSplitCount(6, lethal); got != 10 {
		t.Fatalf("TrampleSplitCount(6, [2,2]) = %d, want 10", got)
	}
	type row struct {
		b0, b1, def uint8
	}
	want := []row{
		{2, 2, 2}, // index 0: exact lethal + max trample
		{2, 3, 1},
		{3, 2, 1},
		{0, 6, 0},
		{1, 5, 0},
		{2, 4, 0},
		{3, 3, 0},
		{4, 2, 0},
		{5, 1, 0},
		{6, 0, 0},
	}
	var out [2]uint8
	for i, w := range want {
		def := TrampleSplitAt(6, lethal, i, out[:])
		if out[0] != w.b0 || out[1] != w.b1 || def != w.def {
			t.Errorf("idx %d: got (%d,%d,%d), want (%d,%d,%d)", i, out[0], out[1], def, w.b0, w.b1, w.def)
		}
	}
}

// With no more power than the lethal total nothing can trample over, and the
// first split is all of it on the last blocker. Recorded games name splits by
// index, so this order may not change.
func TestTrampleSplitOrderWithoutSpillover(t *testing.T) {
	lethal := []uint8{2, 2}
	want := [][2]uint8{{0, 3}, {1, 2}, {2, 1}, {3, 0}}
	if got := TrampleSplitCount(3, lethal); got != len(want) {
		t.Fatalf("TrampleSplitCount(3, [2,2]) = %d, want %d", got, len(want))
	}
	for i, w := range want {
		var out [2]uint8
		if def := TrampleSplitAt(3, lethal, i, out[:]); out != w || def != 0 {
			t.Errorf("idx %d: got %v and %d to the defender, want %v and 0", i, out, def, w)
		}
	}
}

func TestTrampleDivisionAllowsManualOverride(t *testing.T) {
	run := func(pickIdx int) (b1Alive, b2Alive bool, life int16) {
		sc := newScen(t, Config{NoElide: true})
		maw := sc.perm(v.ColossalDreadmaw, 0) // 6/6 trample
		b1 := sc.perm(v.GrizzlyBears, 1)
		b2 := sc.perm(v.GrizzlyBears, 1)
		sc.passUntil(t, kop.StepAttackers)
		sc.do(t, AkAttack, TCode(maw), scAny)
		sc.do(t, AkDone, scAny, scAny)
		sc.passUntil(t, kop.StepBlockers)
		sc.do(t, AkBlock, TCode(b1), TCode(maw))
		sc.do(t, AkBlock, TCode(b2), TCode(maw))
		sc.do(t, AkDone, scAny, scAny)
		sc.passUntil(t, kop.StepDamage)
		d := sc.s.Step()
		if d.Kind != DkChoose || d.Sub != ChDivide || d.Player != 0 || d.N != 10 {
			t.Fatalf("trample division decision: kind=%d sub=%d player=%d n=%d, want ChDivide n=10", d.Kind, d.Sub, d.Player, d.N)
		}
		sc.s.Apply(d.Options[pickIdx])
		sc.passUntil(t, kop.StepMain2)
		sc.s.Step()
		return sc.onBF(b1), sc.onBF(b2), sc.s.pl[1].life
	}

	// Option 0: exact lethal (2, 2) + 2 trample to defending player.
	b1, b2, life := run(0)
	if b1 || b2 || life != 18 {
		t.Fatalf("opt 0: b1=%v b2=%v life=%d, want both dead and life=18", b1, b2, life)
	}

	// Option 9: over-assign all 6 to blocker 0, 0 to blocker 1, 0 to defender.
	b1, b2, life = run(9)
	if b1 || !b2 || life != 20 {
		t.Fatalf("opt 9: b1=%v b2=%v life=%d, want b1 dead, b2 alive, life=20", b1, b2, life)
	}
}
