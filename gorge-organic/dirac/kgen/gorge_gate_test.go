package kgen

import (
	"os"
	"path"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

// gorgeGatePath lists the cards dirac must not lower while gorge plays them
// wrongly (a gorge bug a scenario shows; dirac would copy it in lockstep).
const gorgeGatePath = "dirac/support/gorge-gate.tsv"

// TestGorgeGateCardsNotLowered holds dirac/support/gorge-gate.tsv: every card
// listed there stays not lowered (or refused by name). A lowering that reaches
// one fails here: fix gorge, make the row's scenario pass on the scenario
// bridge, then delete the row.
func TestGorgeGateCardsNotLowered(t *testing.T) {
	b, err := os.ReadFile(path.Join(testRoot, gorgeGatePath))
	if err != nil {
		t.Fatal(err)
	}
	var names []string
	why := map[string]string{}
	for i, l := range strings.Split(string(b), "\n") {
		if l == "" || strings.HasPrefix(l, "#") {
			continue
		}
		f := strings.Split(l, "\t")
		if len(f) != 3 || f[0] == "" || f[1] == "" || f[2] == "" {
			t.Fatalf("%s:%d: want card<TAB>bug<TAB>scenario", gorgeGatePath, i+1)
		}
		names = append(names, f[0])
		why[f[0]] = f[1] + " (scenario " + f[2] + ")"
	}
	if len(names) == 0 {
		t.Skip("the gate lists no card")
	}
	cardsDir := ratchetCards(t)
	d, err := SynthUnionTable(names, cardsDir, "gorge-gate")
	if err != nil {
		t.Fatal(err)
	}
	s := cardset.NewDataSet(d)
	for _, n := range names {
		i, ok := s.Lookup(n)
		if !ok {
			t.Errorf("%s: not in the lowered table: a gate row must name a corpus card", n)
			continue
		}
		switch st := s.Status(i); st {
		case cardset.StatusNotLowered, cardset.StatusRefused:
		default:
			t.Errorf("%s now lowers (%s), but gorge plays it wrongly: %s. Fix gorge first, then delete its %s row", n, st, why[n], gorgeGatePath)
		}
	}
}
