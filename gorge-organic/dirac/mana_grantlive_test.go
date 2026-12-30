package dirac

import (
	"testing"
)

// TestGrantSavePutsListsBack: the lists refreshGrants replaced come back whole
// and in place, whatever their lengths, one of them past sixteen.
func TestGrantSavePutsListsBack(t *testing.T) {
	sc, _, objs := tokScen(t, Config{NoElide: true}, "Forest", "Forest", "Forest")
	g := &grantSrch{k: sc.k, n: len(objs)}
	for i, o := range objs {
		g.cand[i], g.cobj[i] = sc.slot(o), o
		g.ng[i] = uint8(5 + 20*i)
		for j := 0; j < int(g.ng[i]); j++ {
			g.gi[i][j] = int16(100*i + j + 1)
		}
	}
	ng, gi := g.ng, g.gi
	sv := g.refreshGrants(sc.s) // the Forests have no grant: every list goes
	if sv.n != len(objs) || g.ng[0]|g.ng[1]|g.ng[2] != 0 {
		t.Fatalf("replaced %d lists, left %v", sv.n, g.ng[:len(objs)])
	}
	g.restoreGrants(&sv)
	for i := range objs {
		if g.ng[i] != ng[i] {
			t.Fatalf("list %d is %d long, want %d", i, g.ng[i], ng[i])
		}
		for j := 0; j < int(ng[i]); j++ {
			if g.gi[i][j] != gi[i][j] {
				t.Fatalf("list %d entry %d is %d, want %d", i, j, g.gi[i][j], gi[i][j])
			}
		}
	}
}
