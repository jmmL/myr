package oracle

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

// TestKrrikPaysResolutionCosts plays K'rrik, Son of Yawgmoth beside cards that
// ask for {B} as a trigger resolves (CR 107.4f, 118.1): extort's {W/B}, and the
// {1}{W}{B} and {1}{B} of Bloomburrow's reanimating triggers. Every game follows
// gorge, whichever way the pips are paid.
func TestKrrikPaysResolutionCosts(t *testing.T) {
	const krrik = "K'rrik, Son of Yawgmoth"
	deck := []cardset.Entry{
		{Name: krrik, Count: 6}, {Name: "Sorin of House Markov", Count: 8},
		{Name: "Persistent Marshstalker", Count: 5}, {Name: "Zoraline, Cosmos Caller", Count: 5},
		{Name: "Swamp", Count: 10}, {Name: "Plains", Count: 6},
	}
	for name, pol := range map[string]func(uint64) Policy{
		"cast first": castFirstPolicy,
		"random":     func(s uint64) Policy { return RandomPolicy(s) },
		"pay":        func(s uint64) Policy { return extortPolicy(s, "trigger_cost_pay") },
		"pay life":   func(s uint64) Policy { return extortPolicy(s, "pay_life") },
	} {
		t.Run(name, func(t *testing.T) {
			if got := pairPlay(t, [2][]cardset.Entry{deck, deck}, 20, "", true, pol); got.clean != 20 {
				t.Errorf("%d of 20 games clean", got.clean)
			}
		})
	}
}
