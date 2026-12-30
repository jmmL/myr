package rules

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/engine/state"
)

// TestPotentialPlansEmergeFreedCreature: Twisted Riddlekeeper's emerge
// {5}{C}{U} beside an Eldrazi Spawn that Detective's Phoenix is bestowed on,
// with plain lands, all of which the planner prices. The Spawn sacrificed for
// {C} before the cast (CR 605.3a) leaves the Phoenix a creature (CR 702.103f)
// of mana value 3, and with it as the sacrifice the cost is {2}{C}{U}. Seed
// 777, real MH3 pair 1273.
func TestPotentialPlansEmergeFreedCreature(t *testing.T) {
	t.Parallel()
	const phoenix, spawn = "Detective's Phoenix", "Eldrazi Spawn"
	for _, tc := range []struct {
		name  string
		lands []string
		worn  bool
		want  bool
	}{
		{"the board of the game", []string{"Forest", "Mountain", "Mountain", "Island"}, true, true},
		{"exactly enough", []string{"Mountain", "Mountain", "Island"}, true, true},
		{"one land short", []string{"Mountain", "Island"}, true, false},
		{"no blue", []string{"Forest", "Mountain", "Mountain"}, true, false},
		{"no bestowed creature", []string{"Forest", "Mountain", "Mountain", "Island"}, false, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			e := handEngine(t, corpusCard(t, "Twisted Riddlekeeper"))
			id := e.G.Zone(state.ZHand, 0)[0]
			for _, l := range tc.lands {
				putOnBattlefield(t, e, 0, corpusCard(t, l))
			}
			host := onBoard(t, e, 0, "Name:"+spawn+"\nTypes:Creature Eldrazi Spawn\nPT:0/1\nA:AB$ Mana | Cost$ Sac<1/CARDNAME> | Produced$ C | SpellDescription$ x\nOracle:x\n")
			var worn state.ObjID
			if tc.worn {
				worn = putOnBattlefield(t, e, 0, corpusCard(t, phoenix))
				o := e.G.Obj(worn)
				o.CastFlags |= state.FlagBestowed
				o.AttachedTo = host
				if e.IsCreature(worn) {
					t.Fatal("precondition: the bestowed Phoenix is a creature")
				}
			}
			paymentPlanReask(t, e)
			pp, ok := emergePotential(t, e, id)
			if got := ok && pp.Reason == ""; got != tc.want {
				t.Fatalf("emerged cast payable = %v, want %v: %+v", got, tc.want, pp)
			}
			if !tc.want {
				return
			}
			if !slices.ContainsFunc(pp.Script, func(s ScriptStep) bool {
				return slices.ContainsFunc(s.Picks, func(k ScriptPick) bool { return k.Kind == "activate" && k.Obj == host })
			}) {
				t.Fatalf("the script does not sacrifice the Spawn first: %+v", pp.Script)
			}
		})
	}
}
