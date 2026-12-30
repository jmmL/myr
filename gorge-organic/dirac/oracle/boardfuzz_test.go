package oracle

import (
	"encoding/json"
	"reflect"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
)

var boardTestCards = []string{"Ulalek, Fused Atrocity", "Marionette Apprentice", "Spawn-Gang Commander", "Barbarian Ring", "Phyrexian Tower",
	"Path of Annihilation", "Reiterating Bolt", "Dismember", "Frogmyr Enforcer", "Toxic Deluge", "Twisted Riddlekeeper", "Solar Transformer"}

// TestBoardDeal: a seed always deals the same boards, each card is the focus once in a walk through the list, and nothing is on
// the battlefield that a start can't place there.
func TestBoardDeal(t *testing.T) {
	t.Parallel()
	bc, err := SortBoardCards(synthReg(t), boardTestCards)
	if err != nil {
		t.Fatal(err)
	}
	for name, l := range map[string][]string{"Barbarian Ring": bc.hot, "Solar Transformer": bc.Sources, "Spawn-Gang Commander": bc.Makers, "Reiterating Bolt": bc.Costly} {
		if !slices.Contains(l, name) {
			t.Errorf("%s is not in the list it belongs to: %v", name, l)
		}
	}
	focus, rested, themed := map[string]int{}, 0, 0
	for i := range 20 * len(bc.All) {
		b := bc.Deal(3, i)
		if again := bc.Deal(3, i); !reflect.DeepEqual(b, again) {
			t.Fatalf("board %d is dealt in two ways:\n%s%s", i, b, again)
		}
		focus[b.Scenario.Focus]++
		for _, s := range b.Scenario.Seats {
			for _, n := range s.Battlefield {
				if bc.noStart[n] {
					t.Errorf("board %d starts with %s in play", i, n)
				}
			}
		}
		if b.Rest {
			rested++
		}
		if b.Rest && b.Maker == "" {
			t.Errorf("board %d rests a token nothing makes", i)
		}
	}
	for _, n := range bc.All {
		if focus[n] != 20 {
			t.Errorf("%s is the focus of %d boards, want 20", n, focus[n])
		}
		if bc.theme[n] != 0 {
			themed++
		}
	}
	if rested == 0 || themed == 0 {
		t.Errorf("%d rested boards, %d cards with a theme", rested, themed)
	}
}

// TestBoardFindsAFault: Ulalek paid by three Eldrazi Spawn beside Marionette Apprentice wins before the cast, and gorge pays with
// the lands instead. With that fix off (fe56df51d1) the board shows the fault, on the maker's turn and after the tokens rested; with
// it on it shows none. Not parallel: the switch is global.
func TestBoardFindsAFault(t *testing.T) {
	reg := synthReg(t)
	set := cardset.Raw(movedReproSet(t, [2][]string{boardTestCards, slices.Clone(basicLands)}))
	life, low := int32(20), int32(2)
	defer func() { dirac.DebugSacWitnessWinsOff = false }()
	for _, rest := range []bool{false, true} {
		for _, off := range []bool{true, false} {
			dirac.DebugSacWitnessWinsOff = off
			found := 0
			for seed := range uint64(6) {
				b := &FuzzBoard{Maker: "Spawn-Gang Commander", Float: "CCCRR", Rest: rest, Seed: 1000 + 77*seed, Scenario: &Scenario{
					Format: scenarioFormat, Focus: "Ulalek, Fused Atrocity", Players: 2, Game: "constructed", Turn: 1, Phase: "main1", MaxTurns: 6, Filler: "basics", Opponent: "passive",
					Seats: map[string]ScenarioSeat{
						"p0": {Hand: []string{"Ulalek, Fused Atrocity", "Spawn-Gang Commander"}, Life: &life,
							Battlefield: []string{"Forest", "Island", "Swamp", "Mountain", "Plains", "Marionette Apprentice"}},
						"p1": {Life: &low},
					}}}
				// as a saved board is read back
				raw, err := json.Marshal(b)
				if err != nil {
					t.Fatal(err)
				}
				b = new(FuzzBoard)
				if err := json.Unmarshal(raw, b); err != nil {
					t.Fatal(err)
				}
				br := &BoardRun{Corpus: &Corpus{Reg: reg}, Table: func([]string) (cardset.Set, error) { return set, nil }}
				switch o := br.Play(b); o.Verdict {
				case "fault":
					found++
				case "agree":
				default:
					t.Fatalf("%s: %s", o.Verdict, o.Why)
				}
			}
			if (found > 0) != off {
				t.Errorf("rest %v, the fix off %v: %d of 6 boards show a fault", rest, off, found)
			}
		}
	}
}
