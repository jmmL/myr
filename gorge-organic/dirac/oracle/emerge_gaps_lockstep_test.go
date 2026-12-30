package oracle

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

// An emerge cast (Twisted Riddlekeeper) whose mana needs a source outside the
// planner's census is offered and paid as a plain cast is: gorge's prefix
// search taps the source first. The kernel used to leave the cast off the list
// beside a Solar Transformer, and to sacrifice another Eldrazi Spawn than
// gorge when Path of Annihilation's granted colours paid for it.

func emergeGapPlay(t *testing.T, deck []cardset.Entry) {
	t.Helper()
	st := &setsOfferingStats{n: map[string]int{}}
	got := pairPlay(t, [2][]cardset.Entry{deck, deck}, 60, "", true, func(seed uint64) Policy { return setsEmergeProbe(castFirstPolicy(seed), st) })
	if got.clean != 60 {
		t.Errorf("%d of 60 games clean", got.clean)
	}
	if n := st.n["Twisted Riddlekeeper"]; n < 20 {
		t.Errorf("%d emerge casts, want at least 20: the decks do not exercise the cast", n)
	}
}

// TestEmergeBesideEnergyMana: Solar Transformer makes any colour for {E}, and
// most of the decks' blue comes from it.
func TestEmergeBesideEnergyMana(t *testing.T) {
	emergeGapPlay(t, []cardset.Entry{
		{Name: "Twisted Riddlekeeper", Count: 7}, {Name: "Solar Transformer", Count: 7}, {Name: "Hill Giant", Count: 5},
		{Name: "Craw Wurm", Count: 3}, {Name: "Mountain", Count: 7}, {Name: "Forest", Count: 6}, {Name: "Wastes", Count: 3}, {Name: "Island", Count: 2},
	})
}

// TestEmergeBesideGrantedMana: Path of Annihilation's Eldrazi Spawns make any
// colour and are sacrificed for {C} or to the emerge cast.
func TestEmergeBesideGrantedMana(t *testing.T) {
	emergeGapPlay(t, []cardset.Entry{
		{Name: "Twisted Riddlekeeper", Count: 7}, {Name: "Path of Annihilation", Count: 7}, {Name: "Malevolent Rumble", Count: 4},
		{Name: "Craw Wurm", Count: 3}, {Name: "Forest", Count: 13}, {Name: "Mountain", Count: 4}, {Name: "Island", Count: 2},
	})
}
