package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestGrantPlayCostPlainShapes: the prefix search prices a may-play cast of
// every shape gorge's potential planner composes, but a plain cast only of the
// shapes whose "insufficient" gorge keeps (potentialPlayVerdictShared): an
// announced PayLife<X> alone, not a Replicate face nor a fixed life part.
func TestGrantPlayCostPlainShapes(t *testing.T) {
	deck := []cardset.Entry{{Name: "Consign to Memory", Count: 1}, {Name: "Toxic Deluge", Count: 1}, {Name: "Path of Annihilation", Count: 1}, {Name: "Plains", Count: 10}}
	for _, tc := range []struct {
		name, card    string
		life          uint8 // the fixed life part put in place of the announced one
		plain, exiled bool
	}{
		{"replicate", "Consign to Memory", 0, false, true},
		{"announced life", "Toxic Deluge", 0, true, true},
		{"fixed life", "Toxic Deluge", 3, false, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			sc, id := newSetScenTweak(t, "fdnblbmh3", deck, nil)
			c := id[tc.card]
			if tc.life != 0 {
				ac := spellAddCost(sc.k, c)
				if ac.Flags != kop.CostPayLife {
					t.Fatalf("%s's additional cost is not a life part alone: %b", tc.card, ac.Flags)
				}
				ac.N = tc.life
				defer func() { ac.N = 0 }()
			}
			o := sc.hand(c, 0)
			for _, m := range []struct {
				mode uint8
				want bool
			}{{0, tc.plain}, {castMayPlay, tc.exiled}} {
				if _, _, _, ok := sc.s.grantPlayCost(sc.k, 0, MakeAction(AkCast, TCode(o), 0, m.mode), true); ok != m.want {
					t.Errorf("mode %d priced for the prefix search: %v, want %v", m.mode, ok, m.want)
				}
			}
		})
	}
}
