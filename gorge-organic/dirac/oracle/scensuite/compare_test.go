package scensuite

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/oracle"
)

func TestCompareRatchet(t *testing.T) {
	base := Baseline{"a": "pass", "b": "refuses", "c": "pass", "d": "pass", "e": "diverges", "f": "harness"}
	res := []oracle.BridgeResult{
		{Case: "a", Verdict: oracle.BridgeAgree},                                                           // same
		{Case: "b", Verdict: oracle.BridgeAgree},                                                           // rise
		{Case: "c", Verdict: oracle.BridgeDiverges},                                                        // regression
		{Case: "d", Verdict: oracle.BridgeRefuses},                                                         // sanctioned fall
		{Case: "e", Verdict: oracle.BridgeDiverges},                                                        // known
		{Case: "f", Verdict: oracle.BridgeAgree, GorgeFails: []string{"x"}, GorgeOrigFails: []string{"x"}}, // rise
		{Case: "g", Verdict: oracle.BridgeDiverges},                                                        // new divergence
		{Case: "h", Verdict: oracle.BridgeAgree, GorgeFails: []string{"x"}},                                // c was pass? new: rise
	}
	regs, rises := Compare(base, res)
	if len(regs) != 2 || len(rises) != 4 {
		t.Fatalf("regressions %q, rises %q", regs, rises)
	}
}
