package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
)

// TestXCastPaidByWinningSacrifice: Decree of Justice ({X}{X}{2}{W}{W}) at X = 0 needs the {C} of an Eldrazi Spawn beside two Plains and
// a Swamp. The Spawn's death makes Marionette Apprentice take the opponent's last life, but that trigger waits until the spell is cast
// (CR 601.2i, 603.3b), so the cast is offered at any life total, on every menu.
func TestXCastPaidByWinningSacrifice(t *testing.T) {
	defer func() { DebugXWitnessWinOff = false }()
	const decree = "Decree of Justice"
	lockstep := LockstepConfig(SurfaceFull)
	for _, tc := range []struct {
		cfg        Config
		board      []string
		life       int16
		off, offer bool
	}{
		{lockstep, []string{"Plains", "Plains", "Swamp", offerSpawn}, 1, false, true},
		{lockstep, []string{"Plains", "Plains", "Swamp", offerSpawn}, 1, true, false},
		{lockstep, []string{"Plains", "Plains", "Swamp", offerSpawn}, 2, true, true},
		{lockstep, []string{"Plains", "Plains", offerSpawn}, 1, false, false},
		{lockstep, []string{"Plains", "Plains", "Swamp", offerSpawn, offerSpawn, offerSpawn}, 1, false, true}, // X = 1, every payment wins
		{PlayConfig(), []string{"Plains", "Plains", "Swamp", offerSpawn}, 1, false, true},
		{PlayAllConfig(), []string{"Plains", "Plains", "Swamp", offerSpawn}, 1, false, true},
	} {
		DebugXWitnessWinOff = tc.off
		sc, id := offerScen(t, tc.cfg, append(tc.board, "Marionette Apprentice"), []string{decree}, nil)
		s := sc.s
		readySources(s)
		s.pl[1].life = tc.life
		a, ok := playAt(s, id[decree], AkCast)
		if ok != tc.offer {
			t.Errorf("%v, opponent at %d (offerAll %v, fees %v, switch %v): offered %v", tc.board, tc.life, tc.cfg.OfferAll, tc.cfg.PlanFees, tc.off, ok)
		}
		if ok && !finishPlay(s, a) {
			t.Errorf("%v, opponent at %d: taken back", tc.board, tc.life)
		}
		if ok && tc.life == 1 && !s.over {
			t.Errorf("%v: the opponent's last life isn't lost", tc.board)
		}
	}
}

// TestXCastPaymentAimsAway: Havoc Jester's damage for each sacrificed Lotus Petal can go to the opponent, so a player at 1 life is
// still offered Decree of Justice.
func TestXCastPaymentAimsAway(t *testing.T) {
	const decree = "Decree of Justice"
	sc, id := offerScenIn(t, cardsettest.Set(t, "mbc"), LockstepConfig(SurfaceFull),
		[]string{"Plains", "Plains", "Swamp", "Lotus Petal", "Lotus Petal", "Lotus Petal", "Havoc Jester"}, []string{decree}, nil)
	readySources(sc.s)
	sc.s.pl[0].life = 1
	if _, ok := playAt(sc.s, id[decree], AkCast); !ok {
		t.Error("not offered")
	}
}
