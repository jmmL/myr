package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestSpellCarrySelfKeepsEachStamp: a cast trigger that triggered twice gives
// its spell two abilities, each as old as its own resolution (CR 613.7), in
// full: the second does not take the first's place, and more than 256
// timestamps before the spell resolves do not move either (CR 400.7a).
func TestSpellCarrySelfKeepsEachStamp(t *testing.T) {
	sc, id := newSetScenTweak(t, "hosted-cmdr", []cardset.Entry{
		{Name: "Thief of Existence", Count: 1},
		{Name: "Plains", Count: 8},
	}, nil)
	s := sc.s
	k := s.k()
	idx := -1
	for i := range k.t.Overrides {
		if k.t.Overrides[i].Grant[0] != 0 {
			idx = i
		}
	}
	if idx < 0 {
		t.Fatal("precondition: no granting override")
	}
	o := sc.perm(id["Thief of Existence"], 0)
	sl := sc.slot(o)
	// the same object as a spell on the stack while its triggers resolve
	s.objs[o].zone = kop.ZoneStack
	s.stack[0] = stackEntry{kind: seSpell, obj: o, card: id["Thief of Existence"]}
	s.sp, s.res.e.obj = 1, o
	in := &kop.Instr{C: int16(idx)}
	s.ts = 1000
	s.spellCarrySelf(k, in) // 1001
	s.ts = 1010
	s.spellCarrySelf(k, in) // 1011
	s.ts = 2000
	s.objs[o].zone = kop.ZoneBattlefield
	s.spellCarryEnter(k, sl, &s.stack[0])
	var stamps []uint16
	reps := 0
	s.eachOvRec(sl, func(r ovRec) {
		if int(r.idx) == idx+1 {
			stamps = append(stamps, r.ts)
			reps += r.reps()
		}
	})
	// with nothing between them the two share a record at the first's stamp
	if len(stamps) != 1 || stamps[0] != 1001 || reps != 2 {
		t.Fatalf("records %v with %d applications, want one stamped 1001 holding 2", stamps, reps)
	}
	if s.ts != 2000 {
		t.Errorf("the clock reads %d, want 2000", s.ts)
	}
	if s.g.spGrant != ([maxSpellGrants]spellGrant{}) {
		t.Errorf("grants left waiting: %v", s.g.spGrant)
	}
}
