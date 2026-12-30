package dirac

import (
	"math"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// shuffleOpening shuffles player p's library for an opening deal or London
// mulligan redraw. When s.handSmoother is 0 or 1 it falls through to the exact
// single uniform shuffle in shuffleLib (bit-identical, same RNG draw count).
// When s.handSmoother is 2..5 (capped at 5), it deals that many independent
// candidate shuffles and picks one probabilistically weighted by
// max(1, round(10000 * exp(-3 * |lands - target|))) on the top openingHand
// cards, looking only at player p's own library land ratio.
func (s *State) shuffleOpening(p uint8) {
	if s.handSmoother < 2 {
		s.shuffleLib(p)
		return
	}
	pl := &s.pl[p]
	l := pl.lib[pl.libLo:pl.libHi]
	n := len(l)
	if n <= openingHand {
		s.shuffleLib(p)
		return
	}
	cards := s.k().t.Cards
	deckLands := 0
	for _, o := range l {
		if cards[s.objs[o].card].Types&kop.TLand != 0 {
			deckLands++
		}
	}
	if deckLands == 0 || deckLands == n {
		s.shuffleLib(p)
		return
	}

	s.seenShuffle(p) // nobody knows the order any more (zone_seen.go)
	k := int(s.handSmoother)
	if k > 5 {
		k = 5
	}
	orig := make([]Obj, n)
	copy(orig, l)
	target := float64(openingHand) * float64(deckLands) / float64(n)

	cands := make([][]Obj, k)
	weights := make([]int, k)
	totalW := 0
	for c := 0; c < k; c++ {
		cand := make([]Obj, n)
		copy(cand, orig)
		for i := n - 1; i > 0; i-- {
			j := s.rng.IntN(i + 1)
			cand[i], cand[j] = cand[j], cand[i]
		}
		lands := 0
		for _, o := range cand[:openingHand] {
			if cards[s.objs[o].card].Types&kop.TLand != 0 {
				lands++
			}
		}
		w := int(math.Round(10000.0 * math.Exp(-3.0*math.Abs(float64(lands)-target))))
		if w < 1 {
			w = 1
		}
		cands[c] = cand
		weights[c] = w
		totalW += w
	}

	pick := s.rng.IntN(totalW)
	chosen := 0
	for c := 0; c < k; c++ {
		if pick < weights[c] {
			chosen = c
			break
		}
		pick -= weights[c]
	}
	copy(l, cands[chosen])
	if shuffleHooks.n.Load() > 0 {
		shuffleHooks.after(s, p)
	}
}
