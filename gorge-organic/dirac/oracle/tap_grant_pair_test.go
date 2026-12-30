package oracle

import (
	"errors"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
)

// tapGrantReplay is landGrantReplay for the games of a pair the tap-grant
// refusal now keeps out of a deal (a granted convoke or improvise beside a card
// with a plot, warp, sneak, mayhem, ... route): their recordings predate the
// refusal and never cast by such a route under the grant. The refusal is off in
// the child; the mid-game stop (grantRouteStalls) stays on. It returns true in
// the parent, which has nothing left to do.
func tapGrantReplay(t *testing.T) bool {
	t.Helper()
	if isolate(t) {
		return true
	}
	old := dirac.DebugTapGrantNoPairGuard
	dirac.DebugTapGrantNoPairGuard = true
	t.Cleanup(func() { dirac.DebugTapGrantNoPairGuard = old })
	return false
}

// tapGrantRecordings are the recordings and pins (by file name) whose pair the
// tap-grant refusal keeps out of a deal now.
var tapGrantRecordings = map[string]bool{
	"improvise_fallback_dual_land_takes_the_owed_colour": true,
	"mayplay_anytype_cast_census_priced":                 true,
	"restricted_mana_pays_owed_cast_pip":                 true,
	"sacrificed_mana_token_waits_out_the_cast":           true,
	"sacrificed_payment_source_stays_off_battlefield":    true,
	"sneak_filter_fee_beside_restricted_any_colour":      true,
	"TestCopyEachEntersAsOneBatch.0":                     true, // a pin
}

// pairRecordingReplay is the first statement of a subtest that replays the
// recording name: one of a pair a refusal keeps out of a deal now
// (landGrantRecordings, tapGrantRecordings) runs alone in a child process with
// that refusal off, which returns true in the parent; any other runs in
// parallel (it calls t.Parallel itself, so a caller does not).
func pairRecordingReplay(t *testing.T, name string) bool {
	t.Helper()
	switch {
	case landGrantRecordings[name]:
		return landGrantReplay(t)
	case tapGrantRecordings[name]:
		return tapGrantReplay(t)
	}
	t.Parallel()
	return false
}

// TestTapGrantPairRefused: Ironheart's granted improvise beside Elektra's sneak
// is refused when the matchup is built, naming the two; with the refusal off,
// as tapGrantReplay runs a recording, the same decks build.
func TestTapGrantPairRefused(t *testing.T) {
	if isolate(t) {
		return
	}
	pair := []string{"Ironheart, Clever Champion", "Elektra, Daughter of the Hand"}
	deck := []cardset.Entry{{Name: pair[0], Count: 1}, {Name: pair[1], Count: 1}}
	set := cardsettest.Synth(t, "std-msh")
	_, _, _, err := set.Matchup(deck, deck)
	var ir *cardset.InteractionRefusal
	if !errors.As(err, &ir) || ir.Reason != "stackkwgrant" {
		t.Fatalf("the pair builds (err %v), want the stackkwgrant refusal", err)
	}
	for _, n := range pair {
		if !slices.Contains(ir.Cards, n) {
			t.Errorf("refusal names %v, want %s among them", ir.Cards, n)
		}
	}
	dirac.DebugTapGrantNoPairGuard = true
	defer func() { dirac.DebugTapGrantNoPairGuard = false }()
	if _, _, _, err := set.Matchup(deck, deck); err != nil {
		t.Fatalf("with the guard off the pair is still refused: %v", err)
	}
}
