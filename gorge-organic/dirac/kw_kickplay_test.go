package dirac

import "testing"

// Every base cast's marker and every selection of a two-alternative Kicker come
// back out of the one target byte that carries them.
func TestKickRouteTargetByte(t *testing.T) {
	type key struct{ tgt, sel uint8 }
	seen := map[TCode]key{}
	for _, tgt := range []uint8{0, 2, payLifeAltMax, retraceTgt, zeroAltTgt, embAltTgt, zeroAltFreeTgt} {
		if got, sel := kickRouteSplit(uint8(kickRouteTgt(tgt, 0)), false); got != tgt || sel != 0 {
			t.Errorf("single kicker over %d reads as %d selection %d", tgt, got, sel)
		}
		for sel := uint8(1); sel <= 3; sel++ {
			b := kickRouteTgt(tgt, sel)
			if got, s := kickRouteSplit(uint8(b), true); got != tgt || s != sel {
				t.Errorf("selection %d over %d reads as selection %d over %d", sel, tgt, s, got)
			}
			if k, dup := seen[b]; dup {
				t.Errorf("byte %d stands for %v and %v", b, k, key{tgt, sel})
			}
			seen[b] = key{tgt, sel}
		}
	}
}
