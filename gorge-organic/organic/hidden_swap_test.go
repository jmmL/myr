package organic

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// TestHiddenSwapsLeaveObservationUnchanged plays real games and, at each sampled
// decision, builds counterfactual worlds through dirac that differ only in what the
// deciding player cannot see: the opponent's hidden cards are re-dealt, or the
// player's own library is reshuffled. Where the legal menu is unchanged, the
// complete encoded row (tokens, globals, options, own-deck block) must be
// bit-identical.
//
// The expected visibility comes from the engine's counterfactual, not from the
// encoder's own option-decoding helpers. The older checkHiddenAt reused the
// encoder's helper to decide what an option may reveal, so it accepted the land
// play whose unused target field (object 0) named a private card (exp 122). This
// test fails on that encoder (organic-local before the exp 146 fix).
//
// Choice menus (exp 245, 193 item A4): scry, search, discard and the like show the
// chooser's own hidden cards on purpose, so there only the opponent's hidden cards are
// re-dealt, and not while the opponent's hand is revealed to the chooser; at least
// minChoiceSwaps such choices must be checked.
func TestHiddenSwapsLeaveObservationUnchanged(t *testing.T) {
	const minSwaps, minChoiceSwaps = 256, 32
	decks := sampleDecks(t, 8)
	e, b := newTestEnv(t, Config{Decks: decks, Batch: 8, Seed: 21460, Workers: 1})
	choices := make([]int32, 8)
	pool := dirac.NewForkPool()
	var world dirac.State
	world.UseForkPool(pool)
	swaps := [2]int{}
	choiceSwaps := 0
	byKind := map[dirac.DecisionKind]int{}
	for step := 0; step < 3000 && (swaps[0] < minSwaps || swaps[1] < minSwaps || choiceSwaps < minChoiceSwaps); step++ {
		for i, sl := range e.slots {
			choices[i] = 0
			if b.Active[i] == 0 || b.NOpt[i] == 0 {
				continue
			}
			choices[i] = int32(splitmix(uint64(step*8+i)) % uint64(b.NOpt[i]))
			seat := sl.d.Player
			choose := sl.d.Kind == dirac.DkChoose
			if choose && sl.s.HandRevealed(1-seat, seat) {
				continue
			}
			e.encodeAt(sl, &sl.s, &sl.d, i, &Stats{})
			want, deck := e.rowHash(i), e.deckHash(i)
			for kind := range swaps {
				if choose && kind == 1 {
					continue // the choice may show the chooser's own library (scry, search, dig)
				}
				rng := dirac.NewRand(uint64(step*8+i+1), uint64(kind+1))
				world.CopyFrom(&sl.s)
				var before, after [256]dirac.CardID
				if kind == 0 {
					n := world.HiddenCards(1-seat, before[:])
					if n < 2 {
						continue
					}
					cards := before
					world.DealHidden(1-seat, &rng, cards[:n])
					world.HiddenCards(1-seat, after[:])
				} else {
					world.HiddenCards(seat, before[:])
					world.RedealOwnLibrary(seat, &rng)
					world.HiddenCards(seat, after[:])
				}
				if before == after {
					continue
				}
				var d dirac.Decision
				world.StepInto(&d)
				if d.Player != seat || d.Kind != sl.d.Kind || d.Sub != sl.d.Sub ||
					!slices.Equal(d.Options[:d.N], sl.d.Options[:sl.d.N]) {
					continue
				}
				e.encodeAt(sl, &world, &d, i, &Stats{})
				if e.rowHash(i) != want || e.deckHash(i) != deck {
					t.Fatalf("hidden swap (%s) changed the observation: step %d slot %d decision kind %d",
						[2]string{"opponent's hidden cards", "own library order"}[kind], step, i, sl.d.Kind)
				}
				swaps[kind]++
				byKind[sl.d.Kind]++
				if choose {
					choiceSwaps++
				}
			}
			e.encodeAt(sl, &sl.s, &sl.d, i, &Stats{}) // restore the row Step reads
		}
		if err := e.Step(choices); err != nil {
			t.Fatal(err)
		}
	}
	t.Logf("opponent hidden-card swaps: %d, own library reshuffles: %d, at choice menus: %d, by decision kind: %v",
		swaps[0], swaps[1], choiceSwaps, byKind)
	if swaps[0] < minSwaps || swaps[1] < minSwaps || choiceSwaps < minChoiceSwaps {
		t.Fatal("insufficient coverage")
	}
}
