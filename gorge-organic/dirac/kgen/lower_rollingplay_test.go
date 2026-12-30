package kgen

import "testing"

// TestRollingPlayLowers: "you may play it until you exile another card with
// this" lowers on every corpus carrier of the chain (lower_rollingplay.go):
// the source keeps its Imprinted list, and the chain ends the previous
// permission before the dig and imprints the newly exiled card after its
// while-exiled grant.
func TestRollingPlayLowers(t *testing.T) {
	for _, name := range []string{"Unstable Amulet", "Furious Rise", "Superior Foes of Spider-Man"} {
		c := lowerCorpusCard(t, name)
		if len(c.Refusals) != 0 {
			t.Errorf("%s: refusals %v", name, c.Refusals)
			continue
		}
		if !c.ImpPersist {
			t.Errorf("%s: not ImpPersist", name)
		}
		var ops []string
		for _, ab := range c.Abilities {
			for _, in := range ab.Prog {
				switch in.Op {
				case "EndMayImprinted", "Dig", "MayPlay", "ImprintRef":
					ops = append(ops, in.Op)
				}
			}
		}
		want := []string{"EndMayImprinted", "Dig", "MayPlay", "ImprintRef"}
		if len(ops) != len(want) {
			t.Errorf("%s: ops %v, want %v", name, ops, want)
			continue
		}
		for i := range want {
			if ops[i] != want[i] {
				t.Errorf("%s: ops %v, want %v", name, ops, want)
				break
			}
		}
	}
}
