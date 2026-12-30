package search

import (
	"runtime"
	"testing"
)

// pinnedDigest checks a search digest against its pin for this GOARCH. The digests hash float scores (Q, priors,
// root values), and Go fuses x*y+z into one rounding on arm64 but not on amd64, so the same code hashes differently
// on the Mac (exp 245: TestMaxNOffIsBitIdentical and TestRootEvalUnsetMatchesBase failed on darwin/arm64 even at
// e6a6dc4f1a, the commit that set their amd64 pins; they use synthetic cards, so the card corpus is not involved).
// An arch with no pin logs the digest to pin and does not fail.
func pinnedDigest(t *testing.T, name string, got uint64, want map[string]uint64) {
	t.Helper()
	w, ok := want[runtime.GOARCH]
	if !ok {
		t.Logf("%s: digest %016x on %s: no pin for this arch (add it to the test's want map)", name, got, runtime.GOARCH)
		return
	}
	if got != w {
		t.Errorf("%s: digest %016x, want %016x (%s)", name, got, w, runtime.GOARCH)
	}
}
