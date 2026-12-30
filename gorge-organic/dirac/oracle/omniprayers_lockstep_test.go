package oracle

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

// TestFreeAndEnergyCastLockstep: with Omniscience and Primal Prayers on one
// side a small creature in hand has two alternative costs, nothing and {E}
// (CR 118.9a). Both engines list both, in either entry order, and agree on
// every cast.
func TestFreeAndEnergyCastLockstep(t *testing.T) {
	t.Parallel()
	deck := []cardset.Entry{
		{Name: "Llanowar Elves", Count: 6}, {Name: "Amped Raptor", Count: 5}, {Name: "Guide of Souls", Count: 6},
		{Name: "Campus Guide", Count: 5}, {Name: "Serra Angel", Count: 3}, {Name: "Omniscience", Count: 1}, {Name: "Primal Prayers", Count: 1},
		{Name: "Forest", Count: 4}, {Name: "Mountain", Count: 4}, {Name: "Plains", Count: 4}, {Name: "Wastes", Count: 3}, {Name: "Island", Count: 3}, {Name: "Swamp", Count: 3},
	}
	paid, free := 0, 0
	for i, perm := range [][]string{{"Omniscience", "Primal Prayers"}, {"Primal Prayers", "Omniscience"}} {
		m0, set, tbl := permMatchup(t, "omniprayers", deck, perm...)
		for seed := uint64(1); seed <= 10; seed++ {
			m, cfg := *m0, Config{GorgeAutopaySurface: seed%2 == 0}
			k, err := SetSide(set, tbl, cfg)(&m, seed)
			if err != nil {
				t.Fatal(err)
			}
			rnd := RandomPolicy(seed + uint64(i)<<8)
			res := Lockstep(&m, seed, k, PolicyFunc(func(c *PickCtx) Canon {
				pick := rnd.Pick(c)
				seen := map[Ref]Canon{}
				for _, o := range c.D.Options {
					if o.Kind() != ActCast || o.Mode()>>4 == 0 {
						continue
					}
					if first, ok := seen[o.Src()]; ok { // both alternatives of one card
						if seed%3 == 0 {
							free++
							return first
						}
						paid++
						return o
					}
					seen[o.Src()] = o
				}
				return pick
			}), RunConfig{Config: cfg, MaxDecisions: 1500, MaxTurns: 14})
			CloseSide(k)
			if d := res.Div; d != nil {
				t.Errorf("%v seed %d: diverged at decision %d: %s %s %v %s\nref %v\nker %v\nafter %v", perm, seed, d.At, d.What, d.Field, d.Diff, d.Detail,
					d.RefOptions, d.KerOptions, actionStrings(res.Actions[max(0, len(res.Actions)-12):]))
			}
			if res.Stall != "" && res.Stall != "turns" {
				t.Errorf("%v seed %d stops: %s", perm, seed, res.Stall)
			}
		}
	}
	if paid < 10 || free < 5 {
		t.Errorf("cards with both alternatives: %d cast for the second, %d for the first", paid, free)
	}
}
