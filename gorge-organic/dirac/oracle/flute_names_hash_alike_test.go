package oracle

import "testing"

// TestFluteNamesHashAlike: "Kappa Cannoneer" and "Ajani, Nacatl Avenger" share a canonical name value. Counted in CardID order,
// where a back face follows every front, the two engines' Disruptor Flutes named different cards and the {3} more was charged in
// one engine only. canon's TestNameOrdinalFollowsNames pins the order; this is the game that showed it.
func TestFluteNamesHashAlike(t *testing.T) { stdReproNamedServed(t, "flute_names_hash_alike") }
