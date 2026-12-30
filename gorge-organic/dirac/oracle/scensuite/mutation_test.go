package scensuite

import (
	"path/filepath"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/oracle"
)

// TestScenarioMutations: a scenario that passes leaves gorge once dirac's rule
// is switched off, so it does put the rule to the test.
func TestScenarioMutations(t *testing.T) {
	cardsDir := corpusOrSkip(t)
	c, err := oracle.OpenCorpus(cardsDir, "")
	if err != nil {
		t.Fatal(err)
	}
	cases, err := Load([]Source{
		{Label: "mh3-a", Root: filepath.Join(root, "dirac/oracle/testdata/scenbridge/scenarios/mh3-a")},
		{Label: "mh3-c", Root: filepath.Join(root, "dirac/oracle/testdata/scenbridge/scenarios/mh3-c")},
	}, nil)
	if err != nil {
		t.Fatal(err)
	}
	for _, m := range []struct {
		scenario string
		off      *bool
	}{
		{"laelia-the-blade-reforged.json#delving-three-cards-is-one-trigger", &dirac.DebugCostExileNoBatch},                          // CR 603.2c
		{"laelia-the-blade-reforged.json#escape-exiles-four-cards-is-one-trigger", &dirac.DebugCostExileNoBatch},                     // CR 603.2c
		{"laelia-the-blade-reforged.json#collecting-evidence-is-one-trigger", &dirac.DebugCostExileNoBatch},                          // CR 603.2c
		{"laelia-the-blade-reforged.json#exile-cost-picked-from-more-cards-is-one-trigger", &dirac.DebugCostExileNoBatch},            // CR 603.2c
		{"nadu-winged-wisdom.json#nadu-that-left-and-came-back-gives-a-fresh-ability", &dirac.DebugLimitHostNoVer},                   // CR 400.7
		{"winter-moon.json#beside-static-orb-both-limits-hold", &dirac.DebugUntapOneCap},                                             // CR 502.3
		{"flare-of-fortitude.json#life-locked-no-life-for-mana", &dirac.DebugCantChangeLifeNoPayBan},                                 // CR 119.8
		{"corrupted-shapeshifter.json#clone-has-both-choices", &dirac.DebugCopyExcNotInherited},                                      // CR 707.2
		{"corrupted-shapeshifter.json#satya-token-of-the-wall-has-both-choices", &dirac.DebugCopyExcNotInherited},                    // CR 707.2
		{"herigast-rulings.json#delved-cards-count-toward-the-sacrifice", &dirac.DebugEmergeSacNoDelve},                              // CR 601.2f
		{"estrids-invocation-rulings.json#copycrook-as-an-invocation-asks-beside-shifting-woodland", &dirac.DebugCopyGrantTrigMoved}, // CR 707.9a
		{"volatile-stormdrake-rulings.json#hexproof-from-abilities-is-lost-with-hexproof", &dirac.DebugHexproofFromStays},            // CR 702.11
	} {
		t.Run(m.scenario, func(t *testing.T) {
			var one []oracle.BridgeCase
			for _, cs := range cases {
				if strings.HasSuffix(cs.ID(), m.scenario) {
					one = append(one, cs)
				}
			}
			if len(one) != 1 {
				t.Fatalf("%d scenarios of that name", len(one))
			}
			outcome := func() string {
				return Outcome(&Run(c, one, NewTables(cardsDir), oracle.BridgeConfig{Seed: 1}, 1)[0])
			}
			if got := outcome(); got != "pass" {
				t.Fatalf("outcome %s, want pass", got)
			}
			*m.off = true
			defer func() { *m.off = false }()
			if got := outcome(); got != "diverges" {
				t.Errorf("with the rule off: outcome %s, want diverges", got)
			}
		})
	}
}
