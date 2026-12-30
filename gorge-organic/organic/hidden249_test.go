package organic

import (
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/search"
)

// TestHiddenDealsAtEveryDecision (exp 249, 193 item A5) plays random games with every payable option offered and, at
// each decision, twice deals again all cards the deciding player has not been shown (the search's own dealer, which keeps
// shown cards where they lie). The menu and the whole encoded row must be the same in both worlds: also while the opponent's hand
// is revealed, after it was, and with spells and abilities on the stack whose modes were chosen.
// TestHiddenSwapsLeaveObservationUnchanged skips a revealed hand and a menu that changed; this test fails on them.
// HID_SET and HID_DECKS=<glob> play other decks, HID_STEPS sets the length.
func TestHiddenDealsAtEveryDecision(t *testing.T) {
	const B = 32
	set, decks := os.Getenv("HID_SET"), []string(nil)
	if g := os.Getenv("HID_DECKS"); g != "" {
		decks, _ = filepath.Glob(g)
	} else {
		decks = sampleDecks(t, 80)
	}
	steps := 1500
	fmt.Sscan(os.Getenv("HID_STEPS"), &steps)
	e, b := newTestEnv(t, Config{Set: set, Decks: decks, Batch: B, Seed: 24905, Mulligans: 2, AllOptions: true, OppAllOptions: true, SeenWorlds: true, OppSeenWorlds: true})
	opts := search.DefaultOptions()
	opts.KeepSeen = true
	dealer := search.NewSearcher(opts, nil, nil)
	var w, w2 dirac.State
	var d, d2 dirac.Decision
	choices := make([]int32, B)
	checked, moved, revealed, afterReveal, stacked, moded, digs := 0, 0, 0, 0, 0, 0, 0
	bad := map[string]int{}
	var rng uint64 = 249
	var before, after [256]dirac.CardID
	for step := 0; step < steps; step++ {
		for i, sl := range e.slots {
			choices[i] = 0
			if b.Active[i] == 0 || b.NOpt[i] == 0 {
				continue
			}
			rng = splitmix(rng)
			choices[i] = int32(rng % uint64(b.NOpt[i]))
			seat := sl.d.Player
			// two worlds, not the game and a world: a deal counts as something happening, which lists again a play held
			// back for having been taken back twice
			w.CopyFrom(&sl.s)
			w2.CopyFrom(&sl.s)
			rng = splitmix(rng)
			dealer.DealWorld(&w, seat, rng, splitmix(rng))
			rng = splitmix(rng)
			dealer.DealWorld(&w2, seat, rng, splitmix(rng))
			if sl.d.Kind == dirac.DkChoose && sl.d.Sub == dirac.ChGenDig {
				// the player is looking at the top cards, of which the options name only those it may take: keep them
				h := len(sl.s.HandObjs(seat))
				n := sl.s.HiddenCards(seat, before[:])
				top := before[h:min(n, h+10)]
				w.DealLibrary(seat, top)
				w2.DealLibrary(seat, top)
				digs++
			}
			n := w2.HiddenCards(1-seat, before[:])
			w.HiddenCards(1-seat, after[:])
			ownN := w2.HiddenCards(seat, before[n:])
			w.HiddenCards(seat, after[n:])
			if slices.Equal(before[:n+ownN], after[:n+ownN]) {
				continue
			}
			checked++
			for k := range before[:n+ownN] {
				if before[k] != after[k] {
					moved++
				}
			}
			known := false
			for _, o := range sl.s.HandObjs(1 - seat) {
				known = known || sl.s.Known(o, seat)
			}
			sl.s.Project(&sl.p)
			switch {
			case sl.s.HandRevealed(1-seat, seat):
				revealed++
			case known:
				afterReveal++
			}
			if sl.p.NStack > 0 {
				stacked++
				for j := 0; j < int(sl.p.NStack); j++ {
					if sl.p.Stack[j].Mode != 0 {
						moded++
						break
					}
				}
			}
			w.StepInto(&d)
			w2.StepInto(&d2)
			what := fmt.Sprintf("decision %d/%d", sl.d.Kind, sl.d.Sub)
			if card, _, _, ok := sl.s.Building(); ok {
				what += " for " + sl.s.Table().Cards[card].Name
			}
			if d.Player != seat || d.Kind != d2.Kind || d.Sub != d2.Sub || !slices.Equal(d.Options[:d.N], d2.Options[:d2.N]) {
				bad["menu: "+what]++
				continue
			}
			e.encodeAt(sl, &w2, &d2, i, &Stats{})
			want, deck := e.rowHash(i), e.deckHash(i)
			e.encodeAt(sl, &w, &d, i, &Stats{})
			if e.rowHash(i) != want || e.deckHash(i) != deck {
				bad["row: "+what]++
			}
			e.encodeAt(sl, &sl.s, &sl.d, i, &Stats{}) // restore the row Step reads
		}
		if err := e.Step(choices); err != nil {
			t.Fatal(err)
		}
	}
	t.Logf("%d decisions, %d hidden cards changed; opponent's hand revealed %d, partly known %d; stack in use %d, with modes %d; looking at library cards %d",
		checked, moved, revealed, afterReveal, stacked, moded, digs)
	if revealed == 0 && set == "" || afterReveal == 0 || moded == 0 {
		t.Error("the games never reached a revealed hand, a partly known hand or a stack with modes")
	}
	for k, n := range bad {
		t.Errorf("%s: %d", k, n)
	}
}
