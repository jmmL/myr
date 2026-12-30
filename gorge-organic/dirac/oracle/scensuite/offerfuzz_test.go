package scensuite

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/oracle/offerfuzz"
)

// TestOfferedPlaysGoThrough runs the offer fuzzer's standing check
// (dirac/oracle/offerfuzz). It sits here so that the pre-merge engine check,
// which runs this package, runs it too.
func TestOfferedPlaysGoThrough(t *testing.T) {
	news, _, err := offerfuzz.Check(corpusOrSkip(t))
	if err != nil {
		t.Fatal(err)
	}
	for _, n := range news {
		t.Error(n)
	}
}
