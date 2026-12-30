package organic

import (
	"maps"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/search"
)

// TestWorldsHidden248 (exp 248, hidden information): on MH3 held-out decks, a search world dealt with the match's dealer
// (closed list, unbiased_deal, seen_worlds) must be the same, card for card, whatever the opponent's real unseen cards
// and the searching seat's own unseen library order are. The clairvoyant dealer is the control that the test can fail.
// Needs MH3_POOL (held-out decks: its eval split) and BELIEF_POOL (the match's filtered closed list).
func TestWorldsHidden248(t *testing.T) {
	pool, bel := os.Getenv("MH3_POOL"), os.Getenv("BELIEF_POOL")
	if pool == "" || bel == "" {
		t.Skip("MH3_POOL and BELIEF_POOL not set")
	}
	raw, err := os.ReadFile(pool)
	if err != nil {
		t.Fatal(err)
	}
	var decks []string
	for _, ln := range strings.Split(string(raw), "\n")[1:] {
		if f := strings.Split(ln, "\t"); len(f) > 1 && f[1] == "eval" && len(decks) < 24 {
			decks = append(decks, filepath.Join(filepath.Dir(pool), "decks", f[0]+".json"))
		}
	}
	const B = 16
	e, b := newTestEnv(t, Config{Decks: decks, Batch: B, Seed: 24811, Workers: 1, Opp: OppSelf, Mulligans: 2, Set: "fdnblbmh3", PlCtr: true,
		OppBelief: 28366, OppBeliefPools: []string{bel}})
	mk := func(clairvoyant bool) *search.Searcher {
		o := search.DefaultOptions()
		o.ClosedList, o.UnbiasedDeal, o.KeepSeen = true, true, true
		if clairvoyant {
			o.ClosedList, o.Clairvoyant = false, true
		}
		return search.NewSearcher(o, nil, nil)
	}
	dealer, cheat := mk(false), mk(true)
	var world, w0, w1 dirac.State
	var kO [dirac.MaxObj]dirac.Obj
	var kC [dirac.MaxObj]dirac.CardID
	differ := func(d *search.Searcher, sl *slot, seat uint8, s1, s2 uint64) int {
		d.Belief = sl.m.belief
		w0.CopyFrom(&sl.s)
		w1.CopyFrom(&world)
		d.DealWorld(&w0, seat, s1, s2)
		d.DealWorld(&w1, seat, s1, s2)
		n := 0
		for o := dirac.Obj(0); o < dirac.MaxObj; o++ {
			if w0.ObjZone(o) != w1.ObjZone(o) || w0.ObjCard(o) != w1.ObjCard(o) {
				n++
			}
		}
		return n
	}
	// bag is the multiset of p's library cards, and of its hand's with hand set
	bag := func(s *dirac.State, p uint8, hand bool) map[dirac.CardID]int {
		m := map[dirac.CardID]int{}
		for o := dirac.Obj(0); o < dirac.MaxObj; o++ {
			if z := s.ObjZone(o); (z == kop.ZoneLibrary || hand && z == kop.ZoneHand) && s.ObjOwner(o) == p {
				m[s.ObjCard(o)]++
			}
		}
		return m
	}
	choices := make([]int32, B)
	var skipped, ownDeals, ownWrong int
	var swaps, caught, seen [2]int
	for step := 0; step < 1200; step++ {
		for i, sl := range e.slots {
			choices[i] = 0
			if b.Active[i] == 0 || b.NOpt[i] == 0 {
				continue
			}
			choices[i] = int32(splitmix(uint64(step*B+i)) % uint64(b.NOpt[i]))
			seat := sl.d.Player
			if step%5 != 0 || sl.s.HandRevealed(1-seat, seat) {
				continue
			}
			for kind, p := range []uint8{1 - seat, seat} {
				rng := dirac.NewRand(uint64(step*B+i+1), uint64(kind+1))
				world.CopyFrom(&sl.s)
				nk := world.SeenHidden(p, seat, kO[:], kC[:])
				if kind == 0 {
					var cards [256]dirac.CardID
					n := world.HiddenCards(p, cards[:])
					world.DealHidden(p, &rng, cards[:n])
				} else {
					world.RedealOwnLibrary(p, &rng)
				}
				if nk > 0 {
					world.RestoreSeen(p, kO[:], kC[:], nk)
					seen[kind]++
				}
				if !maps.Equal(bag(&world, p, kind == 0), bag(&sl.s, p, kind == 0)) {
					skipped++ // RestoreSeen lost a card: not a re-deal of the same cards
					continue
				}
				moved := false
				for o := dirac.Obj(0); o < dirac.MaxObj; o++ {
					z := sl.s.ObjZone(o)
					moved = moved || (z == kop.ZoneHand || z == kop.ZoneLibrary) && world.ObjCard(o) != sl.s.ObjCard(o)
				}
				if !moved {
					continue
				}
				a, c := splitmix(uint64(step*131+i)), splitmix(uint64(step*977+i))
				if n := differ(dealer, sl, seat, a, c); n > 0 {
					t.Fatalf("step %d slot %d: re-dealing %s changed %d objects of the search world", step, i,
						[2]string{"the opponent's unseen cards", "the own library"}[kind], n)
				}
				swaps[kind]++
				if kind == 1 && nk > 0 {
					ownDeals++
					w0.CopyFrom(&sl.s)
					dealer.DealWorld(&w0, seat, a, c)
					if !maps.Equal(bag(&w0, seat, false), bag(&sl.s, seat, false)) {
						ownWrong++
					}
				}
				if differ(cheat, sl, seat, a, c) > 0 {
					caught[kind]++
				}
			}
		}
		if err := e.Step(choices); err != nil {
			t.Fatal(err)
		}
	}
	t.Logf("worlds unchanged after re-dealing the opponent %d times, the own library %d times; with seen cards kept %v; the "+
		"clairvoyant control changed in %v; %d re-deals skipped; own cards wrong in %d of %d worlds with seen library cards",
		swaps[0], swaps[1], seen, caught, skipped, ownWrong, ownDeals)
	if skipped > 0 || ownWrong > 0 {
		t.Fatal("RestoreSeen changed which cards are hidden")
	}
	if swaps[0] < 1000 || swaps[1] < 1000 || caught[0] < swaps[0]/2 {
		t.Fatal("too little coverage, or the control did not catch the real hand")
	}
}
