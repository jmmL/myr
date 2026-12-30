package dirac

import (
	"testing"

	v "github.com/adams-shaun/gorge/dirac/vanilla"
)

// TestMayPlayHandAltBesideKeywordAlternative: a hand card with a keyword's
// alternative cast (prep.altCost with no alternative-cost static of its own)
// lists the {0} alternative beside its plain cast, for gorge lists the
// keyword as its own cast mode and the {0} cast keeps its index. The card's
// own alternative-cost static (genPrep.altFree) takes the earlier index, so
// the {0} cast then carries its place in the list (mayAltTgt), and stalls
// nothing.
func TestMayPlayHandAltBesideKeywordAlternative(t *testing.T) {
	run := func(t *testing.T, ownStatic bool) (alt, stalled bool) {
		t.Helper()
		tbl, zeroC, _, _, _ := mayPlayHandAltTable()
		sc, first, _ := handAltSetup(t, tbl, zeroC)
		k := sc.s.k()
		if k.gen == nil || k.gen.altFree != nil || k.cards[v.ThinkTwice].altCost {
			t.Fatal("precondition: the vanilla table has an alternative cost of its own")
		}
		k.cards[v.ThinkTwice].altCost = true
		if ownStatic {
			k.gen.altFree = make([]uint8, len(tbl.Cards))
			k.gen.altFree[v.ThinkTwice] = 1
		}
		_, alt = handAltOpts(t, sc, first)
		if ownStatic {
			d := sc.s.Step()
			_, alt = offeredAction(sc.s, &d, func(a Action) bool {
				return a.Kind() == AkCast && a.Source() == TCode(first) && a.Target() == TCode(mayAltTgt(0))
			})
		}
		return alt, sc.s.Stalled() && sc.s.StallReason() == StallZeroAltShared
	}
	if alt, stalled := run(t, false); !alt || stalled {
		t.Fatalf("beside a keyword alternative: {0} cast offered %v, stalled %v; want offered and no stall", alt, stalled)
	}
	if alt, stalled := run(t, true); !alt || stalled {
		t.Fatalf("beside the card's own alternative-cost static: {0} cast offered %v, stalled %v; want offered and no stall", alt, stalled)
	}
}
