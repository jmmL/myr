package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
)

// poisonScratch fills scr with b's when no arm of it is live, as a finished
// combat, resolution or build leaves other bytes there, and reports whether it did.
func poisonScratch(s *State, b uint64) bool {
	if n, _ := scratchLive(s); n != 0 || s.g.evSel != 0 {
		return false
	}
	for i := range s.g.scr {
		s.g.scr[i] = b
	}
	return true
}

// playPoisoned plays one random game twice in step, the second State's idle
// scratch overwritten before every action (after the menu is posed) and before
// every menu, and fails when the two ever pose different decisions.
func playPoisoned(t *testing.T, what string, a, b *State, seed uint64, maxDec int) (dec, poisoned int) {
	t.Helper()
	fills := [2]uint64{0x0101010101010101, ^uint64(0)} // true for every bool, and small or huge numbers
	var da, db Decision
	pol := NewRandomPolicy(seed)
	for i := 0; i < maxDec; i++ {
		if poisonScratch(b, fills[i&1]) {
			poisoned++
		}
		a.StepInto(&da)
		b.StepInto(&db)
		if da.Kind != db.Kind || da.N != db.N || da.Player != db.Player {
			t.Fatalf("%s decision %d: %d options of kind %d, %d of kind %d with the idle scratch overwritten", what, i, da.N, da.Kind, db.N, db.Kind)
		}
		for j := range da.Options[:da.N] {
			if da.Options[j] != db.Options[j] {
				t.Fatalf("%s decision %d option %d: %v, %v with the idle scratch overwritten", what, i, j, da.Options[j], db.Options[j])
			}
		}
		if da.Kind == DkNone {
			break
		}
		poisonScratch(b, fills[1-i&1])
		act := pol.Pick(&da)
		a.Apply(act)
		b.Apply(act)
		dec++
	}
	return dec, poisoned
}

// TestIdleScratchIsNeverRead: nothing reads scr outside an arm's live window
// (scratch.go): games whose idle scratch is overwritten pose the same decisions
// to the end. The mana census read build.holdSelf, and the filter window
// build.e, at priority, where the bytes are whatever arm ran last.
func TestIdleScratchIsNeverRead(t *testing.T) {
	keep := PlayAllConfig()
	keep.KeepHand = 1<<MaxSeats - 1
	cfgs := []Config{PlayConfig(), PlayAllConfig(), {Mulligans: 2, NoElide: true}, keep}
	decks := benchDecks(t, "fdn")
	set := cardsettest.Set(t, "fdn")
	dec, poisoned := 0, 0
	for g := 0; g < 24; g++ {
		tbl, x, y, err := set.Matchup(decks[(g*7919)%len(decks)], decks[(g*104729+31)%len(decks)])
		if err != nil {
			t.Fatalf("pairing %d: %v", g, err)
		}
		cfg, seed := cfgs[g%len(cfgs)], uint64(g)*0x9e37+1
		d, p := playPoisoned(t, "fdn", NewConfig(tbl, x, y, seed, cfg), NewConfig(tbl, x, y, seed, cfg), seed, 2500)
		dec, poisoned = dec+d, poisoned+p
		ReleaseTable(tbl)
	}
	for g, pod := range edhPods(t, 8) { // four seats, and boards with filters
		var a, b State
		seed := uint64(g) + 1
		a.InitN(pod.tbl, pod.decks, MaxSeats, seed, cfgs[g%len(cfgs)])
		b.InitN(pod.tbl, pod.decks, MaxSeats, seed, cfgs[g%len(cfgs)])
		d, p := playPoisoned(t, "edh", &a, &b, seed, 1500)
		dec, poisoned = dec+d, poisoned+p
	}
	t.Logf("%d decisions, the scratch overwritten before %d of them", dec, poisoned)
	if poisoned < dec/4 {
		t.Fatal("the scratch was hardly ever idle")
	}
}

// TestBuildFlagBitsAreDistinct: two flags on one bit make each other's
// question true (bflPlanCut once shared bflUsedMark's: a cast that used a
// once-per-turn permission skipped the planner).
func TestBuildFlagBitsAreDistinct(t *testing.T) {
	var all uint32
	for i, f := range []uint32{bflPushed, bflLowered, bflNoProg, bflManaStep, bflAnyColor, bflCostComp, bflCrime, bflTre,
		bflTargetPaid, bflCostFixed, bflTokenGone, bflUsedMark, bflDilemma, bflWinTap, bflMsDone, bflPayDone, bflPlanCut} {
		if f == 0 || f&(f-1) != 0 || all&f != 0 {
			t.Errorf("flag %d (%#x) is not a bit of its own (taken: %#x)", i, f, all)
		}
		all |= f
	}
}
