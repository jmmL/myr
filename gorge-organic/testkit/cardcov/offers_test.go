package cardcov

import (
	"reflect"
	"testing"

	"github.com/adams-shaun/gorge/testkit/testutil"
)

// TestOfferInventoryPinsMH3Shapes pins the owed offer keys of MH3 cards whose
// options the arena or the lockstep has missed (exp 281): a Charm's modes, a
// land's cycling from hand, a kicker cast, an {X} spell's cycling and its
// optional cycled trigger, an MDFC's land back face, and a transforming card
// whose activated abilities live on its back face.
func TestOfferInventoryPinsMH3Shapes(t *testing.T) {
	t.Parallel()
	reg := testutil.CorpusRegistry(t)
	for name, want := range map[string][]string{
		"Thraben Charm":         {"cast", "f0/s/m0", "f0/s/m1", "f0/s/m2"},
		"Perilous Landscape":    {"f0/a1", "f0/a2@hand", "land"},
		"Wastescape Battlemage": {"cast", "cast/kicked"},
		"Decree of Justice":     {"cast", "f0/a1@hand", "f0/s/x+", "f0/s/x0", "f0/t0/opt"},
		"Fell the Profane":      {"cast", "land/f1"},
		"Ral, Monsoon Mage":     {"cast", "f1/a0", "f1/a1", "f1/a2"},
	} {
		c, ok := reg.Lookup(name)
		if !ok {
			t.Fatalf("%s: not in the corpus", name)
		}
		if got := OfferKeys(c); !reflect.DeepEqual(got, want) {
			t.Errorf("%s: OfferKeys = %v, want %v", name, got, want)
		}
	}
}

// TestOfferKeyWords pins the option-to-key mapping the oracle's counters use.
func TestOfferKeyWords(t *testing.T) {
	t.Parallel()
	for mode, want := range map[string]string{"": "cast", "kicked": "cast/kicked", "kicked_both": "cast/kicked", "flashback": "cast/flashback", "modal_spell": "cast/modal_spell"} {
		if got := CastOfferKey(mode); got != want {
			t.Errorf("CastOfferKey(%q) = %q, want %q", mode, got, want)
		}
	}
	if LandOfferKey("") != "land" || LandOfferKey("modal_land") != "land/f1" {
		t.Errorf("LandOfferKey: %q, %q", LandOfferKey(""), LandOfferKey("modal_land"))
	}
}
