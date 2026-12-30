package oracle

import (
	"testing"
)

// CR 400.7: Hellspark Elemental's printed end-of-turn sacrifice trigger ("At
// the beginning of the end step, sacrifice CARDNAME") was waiting on the stack
// when Rescue the Foal exiled and returned it in the same end step. The
// returned card is a new object, so the trigger's sacrifice finds nothing and
// both engines leave it on the battlefield (decision 296 of dr-mbc-abbb pair
// 760, seed 16801408355894942116; gorge effects sacrificeObjectEligible, the
// kernel's resSrcSlot). Until 26 Dec both sacrificed the returned card. The
// outcome is asserted by the scenario
// hellspark-elemental-blinked-with-its-sacrifice-waiting.
func TestMBCHellsparkElementalReprosLockstep(t *testing.T) {
	t.Parallel()
	stdReproNamed(t, "selfsac_trigger_misses_returned_source")
}
