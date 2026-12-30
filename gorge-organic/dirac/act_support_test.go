package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestSupportNeverAsks: Support's creatures are targets announced before the
// resolution (CR 701.41a), so OpSupport poses no pick: with no target
// announced, or with Support 0, it does nothing even while eligible creatures
// are on the battlefield. TestSupportCastTargets covers announced targets.
func TestSupportNeverAsks(t *testing.T) {
	deck := []cardset.Entry{{Name: "Plains", Count: 20}}
	tbl, _, _, err := cardsettest.Set(t, "fdn").Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	bear := CardID(len(tbl.Cards))
	tbl.Cards = append(tbl.Cards, kop.CardDef{Name: "Test Bear", Types: kop.TCreature, Power: 2, Toughness: 2})
	sc := newScenTable(t, tbl, Config{NoElide: true})
	s, k := sc.s, sc.k
	src, other := sc.perm(bear, 0), sc.perm(bear, 1)
	s.res.e.obj, s.res.e.ctrl, s.res.e.srcVer = src, 0, s.objs[src].ver
	for _, n := range []int{0, 2} {
		in := kop.Instr{Op: kop.OpSupport, Obj: kop.RefTarget0, A: kop.Const(n), C: int16(kop.CtrP1P1) | 0x1000}
		if !s.support(k, &in) {
			t.Fatalf("support %d asks at resolution", n)
		}
		if got := s.perms[s.objs[other].slot].ctrLow(int(kop.CtrP1P1)); got != 0 {
			t.Fatalf("support %d put %d counters on a creature nobody targeted", n, got)
		}
	}
}
