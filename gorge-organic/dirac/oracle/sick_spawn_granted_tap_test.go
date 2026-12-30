package oracle

import "testing"

// TestSickSpawnGrantedTap: a {B/G} cast answered {G} beside Path of Annihilation and two Eldrazi Spawns that came this turn. The
// payment tapped a Spawn for the {T} ability the Path gives it, which it can't use yet (CR 302.6); gorge taps the Forest.
func TestSickSpawnGrantedTap(t *testing.T) { stdReproNamedServed(t, "mana_sick_spawn_granted_tap") }
