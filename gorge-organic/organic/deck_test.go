package organic

import (
	"os"
	"slices"
	"sync"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/search"
)

// exp 099 (deck.go): the deck input is the deciding seat's own list, and never the real opposing list.

const testPool = "../../draft-zero/data/gorge/pool.tsv"

// rowDeck reads row i's deck input as pool card + 1 -> copies.
func rowDeck(b *Buffers, i int) map[int32]int {
	out := map[int32]int{}
	for k := i * DeckK; k < (i+1)*DeckK && b.DeckI[k] != 0; k++ {
		out[b.DeckI[k]] += int(b.DeckN[k])
	}
	return out
}

func entriesMap(l []deckEntry) map[int32]int {
	out := map[int32]int{}
	for _, en := range l {
		out[en.id+1] += int(en.n)
	}
	return out
}

func sameDeck(a, b map[int32]int) bool {
	if len(a) != len(b) {
		return false
	}
	for k, v := range a {
		if b[k] != v {
			return false
		}
	}
	return true
}

// TestDeckRealGames: in real games every row carries exactly the deciding seat's registered deck (from the deck
// file), whichever seat decides; OwnDeckOff leaves it empty.
func TestDeckRealGames(t *testing.T) {
	for _, off := range []bool{false, true} {
		decks := sampleDecks(t, 12)
		e, b := newTestEnv(t, Config{Decks: decks, Batch: 16, Seed: 9, Mulligans: 2, Workers: 1, OwnDeckOff: off})
		want := make([]map[int32]int, len(e.decks))
		for k, d := range e.decks {
			want[k] = map[int32]int{}
			for _, en := range d.Cards {
				want[k][e.poolName[en.Name]+1] += en.Count
			}
		}
		actions := make([]int32, e.Config().Batch)
		rows, seats := 0, [2]int{}
		for step := 0; step < 600; step++ {
			for i := range actions {
				if b.Active[i] != 1 {
					continue
				}
				got := rowDeck(b, i)
				if off {
					if len(got) != 0 {
						t.Fatalf("own_deck_off: row %d has a list", i)
					}
					continue
				}
				seat := b.Seat[i]
				if exp := want[e.slots[i].key[seat]]; !sameDeck(got, exp) {
					t.Fatalf("row %d seat %d: deck %v, want %v", i, seat, got, exp)
				}
				rows++
				seats[seat]++
			}
			if err := e.Step(actions); err != nil {
				t.Fatal(err)
			}
		}
		if !off && (rows == 0 || seats[0] == 0 || seats[1] == 0) {
			t.Fatalf("too few rows checked: %d (%v)", rows, seats)
		}
		if e.Stats().DeckTrunc != 0 {
			t.Fatalf("deck lists truncated: %d", e.Stats().DeckTrunc)
		}
		t.Logf("off=%v: %d rows checked (%v by seat)", off, rows, seats)
	}
}

// TestDeckWorlds: inside play-out search, the searching seat's rows carry its registered list; the imagined
// opponent's rows carry the list its world's closed-list deal implies (every card the searching seat has seen of it,
// and exactly the cards it owns in that world), which is not the real opposing list; with PlayoutClairvoyant (worlds
// keep the opponent's real cards) the imagined opponent gets no list.
func TestDeckWorlds(t *testing.T) {
	if _, err := os.Stat(testPool); err != nil {
		t.Skip("pool not found")
	}
	for _, clair := range []bool{false, true} {
		var mu sync.Mutex
		var own, opp, oppEmpty, oppReal int
		var e *Env
		runPlayoutEnv(t, clair, nil, func(env *Env) {
			e = env
			prev := e.leafHook
			e.leafHook = func(i int, s *dirac.State, d *dirac.Decision) {
				if prev != nil {
					prev(i, s, d)
				}
				sl := e.rowSlot[i]
				if !sl.world {
					return
				}
				got := rowDeck(e.b, i)
				root := uint8(sl.worldRoot)
				mu.Lock()
				defer mu.Unlock()
				if d.Player == root {
					own++
					if exp := entriesMap(sl.m.deck[root]); !sameDeck(got, exp) {
						t.Errorf("searching seat's world row: deck %v, want its registered %v", got, exp)
					}
					return
				}
				opp++
				if clair {
					if len(got) != 0 {
						t.Errorf("clairvoyant world: the imagined opponent got a list")
					}
					oppEmpty++
					return
				}
				var buf [2 * dirac.MaxDeck]dirac.CardID
				n := s.OwnedCards(d.Player, buf[:])
				if exp := entriesMap(deckOf(buf[:n], sl.m.poolOf, nil)); !sameDeck(got, exp) {
					t.Errorf("imagined opponent: deck %v, want the world's owned cards %v", got, exp)
				}
				ns := s.SeenCards(d.Player, root, buf[:])
				for c, k := range entriesMap(deckOf(buf[:ns], sl.m.poolOf, nil)) {
					if got[c] < k {
						t.Errorf("imagined opponent's list lacks a seen card (%d: %d < %d)", c, got[c], k)
					}
				}
				if sameDeck(got, entriesMap(sl.m.deck[d.Player])) {
					oppReal++
				}
			}
		})
		t.Logf("clair=%v: %d searching-seat rows, %d imagined-opponent rows (%d empty, %d equal to the real list)",
			clair, own, opp, oppEmpty, oppReal)
		if own == 0 || opp == 0 {
			t.Fatalf("too few world rows checked")
		}
		if !clair && oppReal*50 > opp {
			t.Fatalf("imagined opponent's list equals the real one in %d of %d rows", oppReal, opp)
		}
	}
}

// TestDeckWorldIgnoresRealOpponent: the same world deal from two copies of a game that differ only in the
// opponent's real hidden cards gives the imagined opponent the same list (and the searching seat its own).
func TestDeckWorldIgnoresRealOpponent(t *testing.T) {
	if _, err := os.Stat(testPool); err != nil {
		t.Skip("pool not found")
	}
	e, b := newTestEnv(t, Config{Decks: sampleDecks(t, 8), Batch: 8, Seed: 21, Mulligans: 2, Workers: 1,
		OppBelief: 400, OppBeliefPool: testPool})
	opts := search.DefaultOptions()
	opts.Sims, opts.ClosedList = 1, true
	if err := opts.Validate(); err != nil {
		t.Fatal(err)
	}
	dealer := search.NewSearcher(opts, nil, nil)
	pool := dirac.NewForkPool()
	dealer.UseForkPool(pool)
	actions := make([]int32, e.Config().Batch)
	checked, changed := 0, 0
	for step := 0; step < 900 && checked < 200; step++ {
		if step%7 == 0 {
			for i := range actions {
				sl := e.slots[i]
				if b.Active[i] != 1 || sl.s.Turn() < 3 || sl.m.belief == nil {
					continue
				}
				root := sl.d.Player
				opp := 1 - root
				var hid [2 * dirac.MaxDeck]dirac.CardID
				n := sl.s.HiddenCards(opp, hid[:])
				if n == 0 {
					continue
				}
				// the other copy: the opponent's hidden cards replaced by the searching seat's deck's cards
				repl := make([]dirac.CardID, n)
				for k := range repl {
					repl[k] = sl.m.ids[root][k%len(sl.m.ids[root])]
				}
				var w1, w2 dirac.State
				w1.UseForkPool(pool)
				w2.UseForkPool(pool)
				w1.CopyFrom(&sl.s)
				w2.CopyFrom(&sl.s)
				rng := dirac.NewRand(uint64(step), uint64(i))
				w2.DealHidden(opp, &rng, repl)
				dealer.Belief = sl.m.belief
				a, bb := search.RedealSeed(uint64(step*31+i), 0)
				dealer.DealWorld(&w1, root, a, bb)
				dealer.DealWorld(&w2, root, a, bb)
				tmp := &slot{e: e, m: sl.m, world: true, worldRoot: int8(root)}
				e.prepDeck(tmp, &w1, opp)
				l1 := slices.Clone(tmp.rowDeck)
				e.prepDeck(tmp, &w2, opp)
				l2 := slices.Clone(tmp.rowDeck)
				if len(l1) == 0 || !slices.Equal(l1, l2) {
					t.Fatalf("imagined opponent's list depends on the real hidden cards: %v vs %v", l1, l2)
				}
				if !sameDeck(entriesMap(l1), entriesMap(sl.m.deck[opp])) {
					changed++
				}
				e.prepDeck(tmp, &w1, root)
				if !slices.Equal(tmp.rowDeck, sl.m.deck[root]) {
					t.Fatalf("searching seat's world list %v, want its registered %v", tmp.rowDeck, sl.m.deck[root])
				}
				checked++
			}
		}
		if err := e.Step(actions); err != nil {
			t.Fatal(err)
		}
	}
	t.Logf("%d positions dealt twice; imagined opponent's list differs from the real one in %d", checked, changed)
	if checked < 20 || changed*10 < checked*9 {
		t.Fatalf("too few checks (%d) or the imagined list is often the real one (%d differ)", checked, changed)
	}
}
