package oracle

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/canon"
	"github.com/adams-shaun/gorge/dirac/cardset"
)

// TestEmergeXLockstep: with Herigast out a creature spell with {X} in its mana
// cost can be cast by emerge. X is announced, then the creature is sacrificed,
// and its mana value pays for X too (CR 601.2b, 107.3a, 702.119a). Both engines
// ask the same values and agree on every cast.
func TestEmergeXLockstep(t *testing.T) {
	t.Parallel()
	deck := []cardset.Entry{
		{Name: "Nyxborn Hydra", Count: 7}, {Name: "Wildwood Scourge", Count: 7}, {Name: "Serra Angel", Count: 5},
		{Name: "Llanowar Elves", Count: 5}, {Name: "Herigast, Erupting Nullkite", Count: 1}, {Name: "Rosheen, Roaring Prophet", Count: 1}, {Name: "Worn Powerstone", Count: 2},
		{Name: "Forest", Count: 8}, {Name: "Mountain", Count: 4}, {Name: "Plains", Count: 4}, {Name: "Wastes", Count: 2}, {Name: "Island", Count: 2}, {Name: "Swamp", Count: 2},
	}
	casts, over := 0, 0
	for i, perm := range [][]string{{"Herigast, Erupting Nullkite"}, {"Herigast, Erupting Nullkite", "Serra Angel"}, {"Rosheen, Roaring Prophet", "Herigast, Erupting Nullkite"},
		// a tax the reduction pays too, and a kicker {X} (CR 601.2f)
		{"Herigast, Erupting Nullkite", "Sphere of Resistance", "Thorn of Amethyst"}, {"Herigast, Erupting Nullkite", "Thieving Skydiver", "Worn Powerstone"},
		// mana abilities of creatures, granted (CR 601.2g)
		{"Herigast, Erupting Nullkite", "Path of Annihilation"}, {"Herigast, Erupting Nullkite", "Path of Annihilation", "Sphere of Resistance"}} {
		m0, set, tbl := permMatchup(t, "emergex", deck, perm...)
		perCasts := 0
		for seed := uint64(1); seed <= 20; seed++ {
			m, cfg := *m0, Config{GorgeAutopaySurface: seed%2 == 0}
			k, err := SetSide(set, tbl, cfg)(&m, seed)
			if err != nil {
				t.Fatal(err)
			}
			rnd := RandomPolicy(seed + uint64(i)<<8)
			emerging := false
			res := Lockstep(&m, seed, k, PolicyFunc(func(c *PickCtx) Canon {
				pick := rnd.Pick(c)
				if emerging && len(c.D.Options) > 1 {
					emerging = false
					if len(c.D.Options) > 14 { // more than the twelve lands and their X could pay
						over++
					}
					return c.D.Options[(int(seed)*7)%len(c.D.Options)]
				}
				for _, o := range c.D.Options {
					if o.Kind() == ActCast && o.Mode()&15 == canon.CastModeOther && seed%3 != 0 {
						casts++
						perCasts++
						emerging = true
						return o
					}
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
		if perCasts == 0 {
			t.Errorf("%v: no emerge cast", perm)
		}
	}
	t.Logf("%d emerge casts, %d with more than fourteen values of X", casts, over)
	if casts < 20 || over < 5 {
		t.Errorf("%d emerge casts, %d with more than fourteen values of X", casts, over)
	}
}
