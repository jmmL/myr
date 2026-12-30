package rules

import (
	"fmt"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/testkit/testutil"
)

// Two artifacts announced for improvise each pay {1} of the total cost, which the
// emerge sacrifice has reduced (CR 601.2f, 702.119a, 702.126a). With Herigast (mana
// value 9), which grants the emerge, and Grizzly Bears, Nyxborn Hydra ({X}{G}) starts at
// X = 4 with the Bears, and Herigast may be sacrificed from X = 11 on.
func TestEmergeSacrificeLeavesImproviseSomethingToPay(t *testing.T) {
	t.Parallel()
	for _, c := range []struct {
		x    int
		sac  string
		fail string // the answer refused, "" for none
	}{
		{4, "p0:Grizzly Bears", ""},
		{3, "p0:Grizzly Bears", `"X = 3" not offered`},
		{10, "p0:Herigast, Erupting Nullkite", `"p0:Herigast, Erupting Nullkite" not offered`},
		{11, "p0:Herigast, Erupting Nullkite", ""},
	} {
		sc := oracleScenario{
			Name: "emerge-sacrifice-after-improvise", CR: []string{"601.2f"}, Why: "the taps need generic mana to pay",
			Setup: map[string]oracleSeat{
				"p0": {Battlefield: []string{"Herigast, Erupting Nullkite", "Grizzly Bears", "Archway of Innovation", "Goldvein Pick", "Goldvein Pick"},
					Hand: []string{"Nyxborn Hydra"}},
				"p1": {},
			},
			Steps: []oracleStep{
				{Op: "mana", Seat: 0, Mana: "U"},
				{Op: "activate", Seat: 0, Card: "p0:Archway of Innovation", Ability: "The next spell"},
				{Op: "resolve", Seat: 0},
				{Op: "mana", Seat: 0, Mana: "GGGGGGGGGGGGGG"},
				{Op: "cast", Seat: 0, Card: "p0:Nyxborn Hydra", CastMode: "emerged", Answers: []oracleAnswer{
					{Kind: "any", Pick: []string{"p0:Goldvein Pick", "p0:Goldvein Pick#2"}},
					{Kind: "any", Pick: []string{fmt.Sprint("X = ", c.x)}}, {Kind: "any", Pick: []string{c.sac}}}},
				{Op: "resolve", Seat: 0},
			},
			Expect: []oracleExpect{{Card: "p0:Nyxborn Hydra", Zone: "battlefield"}, {Card: c.sac, Zone: "graveyard"}},
		}
		fails, _, _ := runOracleScenario(testutil.CorpusRegistry(t), sc)
		if got := strings.Join(fails, "\n"); c.fail == "" && got != "" || !strings.Contains(got, c.fail) {
			t.Errorf("X = %d, %s: %s", c.x, c.sac, got)
		}
	}
}
