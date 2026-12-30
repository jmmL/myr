package kgen

import "testing"

// definedRefsSlice1Carriers lower through three Defined$ referents gorge
// resolves: Regenerate over Defined$ Valid <filter> (every battlefield
// permanent the filter admits gets a shield), the unless payer
// TriggeredSourceSAController on a BecomesTarget watcher (gorge's one resolver
// for it and TriggeredSourceController: the targeting spell's controller), and
// a hand move over DefinedPlayer$ Player (every player, active player first,
// each picking from their own hand; onto the battlefield, the picks then move
// together).
var definedRefsSlice1Carriers = []string{
	"Wrap in Vigor", "Loxodon Hierarch", "Golgari Charm", "Wail of the Nim",
	"Frost Titan", "Reality Smasher", "Diffusion Sliver", "Amulet of Safekeeping", "Unsettled Mariner",
	"Mind Swords", "Sadistic Augermage",
	"Show and Tell", "Kynaios and Tiro of Meletis",
}

func TestDefinedRefsSlice1(t *testing.T) {
	names := append([]string{}, definedRefsSlice1Carriers...)
	got := buildNamed(t, names)
	for _, n := range definedRefsSlice1Carriers {
		rs, ok := got[n]
		if !ok {
			t.Errorf("%s: not lowered (corpus missing?)", n)
			continue
		}
		if len(rs) != 0 {
			t.Errorf("%s: refused: %q", n, rs)
		}
	}
}
