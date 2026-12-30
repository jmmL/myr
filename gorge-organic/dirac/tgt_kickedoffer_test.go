package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

// offersKickedCast reports whether the decision offers o's kicked cast (the
// AkCast action whose mode bit 0 is set) and its plain cast.
func offersKickedCast(s *State, o Obj) (kicked, plain bool) {
	d := s.Step()
	for i := 0; i < int(d.N); i++ {
		a := d.Options[i]
		if a.Kind() != AkCast || Obj(a.Source()) != o {
			continue
		}
		if a.Mode()&1 != 0 { // seat-ok: a cast-mode bit
			kicked = true
		} else {
			plain = true
		}
	}
	return kicked, plain
}

// TestKickedUniqueChainCastOffer: Urborg Repossession's kicked cast also
// returns "another target permanent card from your graveyard" (TargetUnique$,
// owed only when kicked), so one permanent card in the graveyard leaves it no
// distinct target: the plain cast is offered, the kicked one is not (gorge
// kickedChainTargetsAvailable; offering it could only end in the CR 733.1
// reversal). A second permanent card offers it.
func TestKickedUniqueChainCastOffer(t *testing.T) {
	for _, tc := range []struct {
		permanents int
		want       bool
	}{{1, false}, {2, true}} {
		sc, id := synthScen(t, "dr-mbc-baba", "Urborg Repossession", "Novice Occultist", "Swamp", "Forest")
		for i := 0; i < 3; i++ {
			sc.perm(id["Swamp"], 0)
			sc.perm(id["Forest"], 0)
		}
		sc.grave(id["Novice Occultist"], 0, tc.permanents)
		rep := sc.hand(id["Urborg Repossession"], 0)
		kicked, plain := offersKickedCast(sc.s, rep)
		if !plain {
			t.Fatalf("%d permanent cards: the plain cast must be offered (precondition)", tc.permanents)
		}
		if kicked != tc.want {
			t.Fatalf("%d permanent cards in the graveyard: kicked cast offered = %v, want %v", tc.permanents, kicked, tc.want)
		}
	}
}

// TestKickedOfferWhenThePaymentEatsATarget: Phyrexian Tower's {B}{B} is needed
// for the kicker and one creature can be sacrificed for it. Kicked, Expel the
// Unworthy can take a creature of any mana value and Divine Resilience needs no
// target (CR 601.2b-c), so both are offered; the plain casts keep the creature.
func TestKickedOfferWhenThePaymentEatsATarget(t *testing.T) {
	for _, tc := range []struct {
		card   string
		plains int
		theirs string
	}{{"Expel the Unworthy", 3, "Quakestrider Ceratops"}, {"Divine Resilience", 2, ""}} {
		sc, id := newSetScenTweak(t, "fdnblbmh3", []cardset.Entry{
			{Name: tc.card, Count: 1}, {Name: "Plains", Count: 10}, {Name: "Phyrexian Tower", Count: 1},
			{Name: "Savannah Lions", Count: 1}, {Name: "Quakestrider Ceratops", Count: 1},
		}, nil)
		for range tc.plains {
			sc.perm(id["Plains"], 0)
		}
		sc.perm(id["Phyrexian Tower"], 0)
		sc.perm(id["Savannah Lions"], 0)
		if tc.theirs != "" {
			sc.perm(id[tc.theirs], 1)
		}
		if kicked, plain := offersKickedCast(sc.s, sc.hand(id[tc.card], 0)); !kicked || !plain {
			t.Errorf("%s: kicked cast offered = %v, plain = %v, want both", tc.card, kicked, plain)
		}
	}
}
