package dirac

import (
	"fmt"
	"hash/fnv"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
	v "github.com/adams-shaun/gorge/dirac/vanilla"
)

func smoothDeck(lands, spells int) []CardID {
	d := make([]CardID, 0, lands+spells)
	for i := 0; i < lands; i++ {
		d = append(d, v.Forest)
	}
	for i := 0; i < spells; i++ {
		d = append(d, v.GrizzlyBears)
	}
	return d
}

func handLandCount(s *State, p uint8) int {
	cards := s.k().t.Cards
	pl := &s.pl[p]
	n := 0
	for i := uint8(0); i < pl.handN; i++ {
		if cards[s.objs[pl.hand[i]].card].Types&kop.TLand != 0 {
			n++
		}
	}
	return n
}

func deckCardsMultiset(s *State, p uint8) []CardID {
	pl := &s.pl[p]
	out := make([]CardID, 0, int(pl.handN)+int(pl.libHi-pl.libLo))
	for i := uint8(0); i < pl.handN; i++ {
		out = append(out, s.objs[pl.hand[i]].card)
	}
	for i := pl.libLo; i < pl.libHi; i++ {
		out = append(out, s.objs[pl.lib[i]].card)
	}
	slices.Sort(out)
	return out
}

func handAndLibCards(s *State, p uint8) []CardID {
	pl := &s.pl[p]
	out := make([]CardID, 0, int(pl.handN)+int(pl.libHi-pl.libLo))
	for i := uint8(0); i < pl.handN; i++ {
		out = append(out, s.objs[pl.hand[i]].card)
	}
	for i := pl.libLo; i < pl.libHi; i++ {
		out = append(out, s.objs[pl.lib[i]].card)
	}
	return out
}

func TestHandSmootherOffBitIdentical(t *testing.T) {
	d0 := smoothDeck(17, 23)
	d1 := smoothDeck(17, 23)
	for seed := uint64(1); seed <= 25; seed++ {
		s0 := NewConfig(v.Table, d0, d1, seed, Config{Mulligans: 2, NoElide: true, HandSmoother: 0})
		s1 := NewConfig(v.Table, d0, d1, seed, Config{Mulligans: 2, NoElide: true, HandSmoother: 1})
		if s0.RNGDraws() != s1.RNGDraws() {
			t.Fatalf("seed %d: draws %d vs %d", seed, s0.RNGDraws(), s1.RNGDraws())
		}
		for p := uint8(0); p < 2; p++ {
			if !slices.Equal(handAndLibCards(s0, p), handAndLibCards(s1, p)) {
				t.Fatalf("seed %d seat %d: cards differ between HandSmoother=0 and 1", seed, p)
			}
		}
	}
}

// The first cards of two deals and the draws they took, from the engine before the smoother (3d940a583f): off deals the same.
func TestHandSmootherOffDealsAsBefore(t *testing.T) {
	h := fnv.New64a()
	for seed := uint64(1); seed <= 200; seed++ {
		s := NewConfig(v.Table, smoothDeck(17, 23), smoothDeck(16, 24), seed, Config{Mulligans: 2, NoElide: true})
		fmt.Fprintln(h, handAndLibCards(s, 0), handAndLibCards(s, 1), s.StartingPlayer(), s.RNGDraws())
	}
	if got := h.Sum64(); got != 0x45a9ed62b4e6832b {
		t.Fatalf("the deals hash to %#x", got)
	}
}

func TestHandSmootherDistribution(t *testing.T) {
	const seeds = 2000
	d0 := smoothDeck(17, 23)
	d1 := smoothDeck(17, 23)
	wantSet := slices.Clone(d0)
	slices.Sort(wantSet)

	var offLow, offMid, smLow, smMid, mullLow, mullMid int
	for seed := uint64(1); seed <= seeds; seed++ {
		sOff := NewConfig(v.Table, d0, d1, seed, Config{Mulligans: 2, NoElide: true, HandSmoother: 0})
		lcOff := handLandCount(sOff, 0)
		if lcOff <= 1 {
			offLow++
		}
		if lcOff >= 2 && lcOff <= 4 {
			offMid++
		}

		sSm := NewConfig(v.Table, d0, d1, seed, Config{Mulligans: 2, NoElide: true, HandSmoother: 3})
		if !slices.Equal(deckCardsMultiset(sSm, 0), wantSet) {
			t.Fatalf("seed %d: smoothed opening deal altered deck multiset", seed)
		}
		lcSm := handLandCount(sSm, 0)
		if lcSm <= 1 {
			smLow++
		}
		if lcSm >= 2 && lcSm <= 4 {
			smMid++
		}

		// Force both seats to mulligan once so the redraw path is also measured.
		sSm.Step()
		sSm.Apply(MakeAction(AkMulligan, 0, 0, 0))
		sSm.Step()
		sSm.Apply(MakeAction(AkMulligan, 0, 0, 0))
		sSm.Step()
		if !slices.Equal(deckCardsMultiset(sSm, 0), wantSet) {
			t.Fatalf("seed %d: smoothed mulligan altered deck multiset", seed)
		}
		lcMull := handLandCount(sSm, 0)
		if lcMull <= 1 {
			mullLow++
		}
		if lcMull >= 2 && lcMull <= 4 {
			mullMid++
		}
	}

	offLowPct := 100.0 * float64(offLow) / seeds
	smLowPct := 100.0 * float64(smLow) / seeds
	smMidPct := 100.0 * float64(smMid) / seeds
	mullLowPct := 100.0 * float64(mullLow) / seeds
	mullMidPct := 100.0 * float64(mullMid) / seeds
	t.Logf("off: 0-1=%0.2f%% 2-4=%0.2f%% | smooth(3): 0-1=%0.2f%% 2-4=%0.2f%% | mull(3): 0-1=%0.2f%% 2-4=%0.2f%%",
		offLowPct, 100.0*float64(offMid)/seeds, smLowPct, smMidPct, mullLowPct, mullMidPct)

	if offLowPct <= 10.0 {
		t.Fatalf("unsmoothed 0-1 land share %.2f%% unexpectedly low", offLowPct)
	}
	if smLowPct >= 2.5 {
		t.Fatalf("smoothed 0-1 land share %.2f%% >= 2.5%%", smLowPct)
	}
	if smMidPct <= 95.0 {
		t.Fatalf("smoothed 2-4 land share %.2f%% <= 95%%", smMidPct)
	}
	if mullLowPct >= 2.5 {
		t.Fatalf("smoothed mulligan 0-1 land share %.2f%% >= 2.5%%", mullLowPct)
	}
	if mullMidPct <= 95.0 {
		t.Fatalf("smoothed mulligan 2-4 land share %.2f%% <= 95%%", mullMidPct)
	}
}

func TestHandSmootherNoOpponentLeak(t *testing.T) {
	d0 := smoothDeck(17, 23)
	opps := [][]CardID{
		smoothDeck(0, 40),
		smoothDeck(40, 0),
		smoothDeck(17, 23),
	}
	for seed := uint64(1); seed <= 25; seed++ {
		ref := NewConfig(v.Table, d0, opps[0], seed, Config{Mulligans: 2, NoElide: true, HandSmoother: 3})
		refCards := handAndLibCards(ref, 0)
		for i := 1; i < len(opps); i++ {
			got := NewConfig(v.Table, d0, opps[i], seed, Config{Mulligans: 2, NoElide: true, HandSmoother: 3})
			if !slices.Equal(handAndLibCards(got, 0), refCards) {
				t.Fatalf("seed %d opp %d: player 0 opening hand/library changed with opponent deck", seed, i)
			}
		}
	}
}
