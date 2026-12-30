package oracle

import "testing"

// TestJoinedPaymentReprosLockstep replays two synthetic-pool games the joined
// engines once disagreed on.
//
// A creature activation's {4}{W} was part-paid by Phyrexian Tower before the
// play. The kernel then tapped two more lands before the target ask, because a
// Plains with an everything counter (Omo, Queen of Vesuva) read as an
// any-colour source. gorge taps them after the targets (CR 601.2c, 601.2g).
//
// Camellia's forage was paid with a Treasure's mana, and gorge then offered the
// sacrificed Treasure token as a graveyard card to exile (CR 108.2b, 111.7).
func TestJoinedPaymentReprosLockstep(t *testing.T) {
	t.Parallel()
	stdReproNamed(t, "activation_prefix_leaves_omo_land_untapped")
	stdReproNamed(t, "forage_offers_no_sacrificed_token")
}
