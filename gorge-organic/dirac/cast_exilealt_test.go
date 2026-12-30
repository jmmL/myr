package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestExiledCardAtAnotherCostFromUntappedLands: a card that may be played from
// exile is offered at an alternative cost whose mana the untapped lands pay (CR
// 118.9, 601.2g), goes through, and is not offered one land short. gorge's list
// of potential plays does not name such a cast, so the lockstep leaves it out.
func TestExiledCardAtAnotherCostFromUntappedLands(t *testing.T) {
	const (
		levy, flute = "Charitable Levy", "Disruptor Flute" // {1} more for noncreature spells; {3} more for the named card
		flare       = "Flare of Cultivation"               // sacrifice a nontoken green creature
		endurance   = "Endurance"                          // evoke: exile a green card from hand
		tamiyo      = "Tamiyo, Inquisitive Student"
	)
	forests := func(n int, more ...string) []string {
		for ; n > 0; n-- {
			more = append(more, "Forest")
		}
		return more
	}
	islands := []string{"Island", "Island", "Island"}
	for _, tc := range []struct {
		name, card string
		board      []string
		hand       []string
		energy     uint8
		want       bool
	}{
		{"Flare under Levy", flare, forests(1, levy, "Annoyed Altisaur"), nil, 0, true},
		{"Flare under Levy, no land", flare, forests(0, levy, "Annoyed Altisaur"), nil, 0, false},
		{"evoke for mana", aeDrifter, islands, nil, 0, true},
		{"evoke for mana, a land short", aeDrifter, islands[:2], nil, 0, false},
		{"evoke under Flute", endurance, forests(3, flute), []string{"Annoyed Altisaur"}, 0, true},
		{"evoke under Flute, a land short", endurance, forests(2, flute), []string{"Annoyed Altisaur"}, 0, false},
		{"Prayers under Flute", tamiyo, forests(3, "Primal Prayers", flute), nil, 1, true},
		{"Prayers under Flute, a land short", tamiyo, forests(2, "Primal Prayers", flute), nil, 1, false},
		{"Prayers under Flute, no energy", tamiyo, forests(3, "Primal Prayers", flute), nil, 0, false},
	} {
		sc, id, o := aeScen(t, PlayAllConfig(), tc.board, "exile", tc.card, tc.hand...)
		s := sc.s
		*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0, turn: mayWord(s.turn)}
		s.g.nmay++
		s.g.energy[0] = tc.energy
		var d Decision
		s.StepInto(&d)
		if d.Sub == ChGenName { // the Flute asks for its name
			for _, a := range d.Options[:d.N] {
				if CardID(a.Mode()) == id[tc.card] {
					s.Apply(a)
					s.StepInto(&d)
					break
				}
			}
		}
		n := 0
		for _, a := range d.Options[:d.N] {
			if a.Kind() == AkPass || a.Source() != TCode(o) {
				continue
			}
			n++
			for seed := uint64(1); seed <= 4; seed++ {
				if _, _, bad := xAnswers(s, a, seed); bad != "" {
					t.Errorf("%s: %s", tc.name, bad)
				}
			}
		}
		if n > 0 != tc.want {
			t.Errorf("%s: %d casts offered, want %v", tc.name, n, tc.want)
		}
	}
}

// TestKrrikSacrificedBesideArenaOfGlory: Phyrexian Tower's only creature is
// K'rrik, and with him goes the life payment for the {B} of a spell not yet
// announced. Arena of Glory's {R} ability takes the search for such a prefix
// another way than a Mountain does, and it has to end the same: no offer that
// is then taken back. On the menu with every play the Tower may take K'rrik
// once the 2 life are announced and the cost is fixed (CR 601.2b, 601.2f-g).
func TestKrrikSacrificedBesideArenaOfGlory(t *testing.T) {
	const krrik = "K'rrik, Son of Yawgmoth"
	for _, tc := range []struct {
		land string
		more []string
		want bool
	}{
		{"Mountain", nil, false},
		{"Arena of Glory", nil, false},
		{"Mountain", []string{"Etched Slith"}, true},
		{"Arena of Glory", []string{"Etched Slith"}, true},
	} {
		for _, cfg := range []Config{PlayAllConfig(), PlayConfig()} {
			sc, _, o := aeScen(t, cfg, append([]string{"Island", tc.land, "Phyrexian Tower", krrik}, tc.more...), "hand", "Necrodominance")
			s := sc.s
			s.pl[0].life = 3
			var d Decision
			s.StepInto(&d)
			a, got := offeredAction(s, &d, func(a Action) bool { return a.Kind() == AkCast && a.Source() == TCode(o) })
			if want := tc.want || cfg.OfferAll != 0; got != want {
				t.Errorf("%s %v (offerAll %v): offered %v, want %v", tc.land, tc.more, cfg.OfferAll, got, want)
			}
			if r := coverRNG(1); got && cfg.OfferAll != 0 && !stDone(s, a, r.n) {
				t.Errorf("%s %v: taken back", tc.land, tc.more)
			}
		}
	}
}
