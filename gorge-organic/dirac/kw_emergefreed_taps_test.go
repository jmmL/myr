package dirac

import (
	"slices"
	"testing"
)

// TestFreedCreatureBesideImprovise: a bestowed creature on an Eldrazi Spawn, on the bots' menu, with Archway of Innovation's improvise
// for the next spell. The Spawn is sacrificed for {C} before the cast and the freed creature is the emerge sacrifice or the target (CR
// 605.3a, 702.103f, 601.2h), whether or not artifacts are tapped (CR 702.126a: "may").
func TestFreedCreatureBesideImprovise(t *testing.T) {
	const (
		archway, nantuko, unicorn = "Archway of Innovation", "Springheart Nantuko", "Nyxborn Unicorn"
		riddle, crab, hydra, elk  = "Twisted Riddlekeeper", "Crabomination", "Nyxborn Hydra", "Trickster's Elk"
		pick                      = "Goldvein Pick"
	)
	board := []string{offerSpawn, nantuko, "Island", offerSpawn, offerTreasure, pick, "Swamp", "Swamp"}
	path := []string{offerSpawn, nantuko, "Island", "Mountain", "Plains", ccPath, offerTreasure}
	for _, tc := range []struct {
		name  string
		board []string
		aura  string // enchants the first Spawn
		spell string
		kind  ActionKind
		off   *bool // the mutation switch
		want  bool  // offered, and every answer completes it
		back  bool  // offered, and taken back
	}{
		{"{3}{C}{U} from two Spawns, two artifacts and three lands", board, nantuko, riddle, AkMayFlash, nil, true, false},
		{"mutation: the credit's word", board, nantuko, riddle, AkMayFlash, &DebugEmergeFreedTapsLoose, false, true},
		{"the same with nothing to spare", board[:6], nantuko, riddle, AkMayFlash, nil, true, false},
		{"one artifact short", board[:5], nantuko, riddle, AkMayFlash, nil, false, false},
		{"the Spawn taps through Path, then makes {C}", slices.Concat(path[:4], path[5:]), nantuko, riddle, AkMayFlash, nil, true, false},
		{"mutation: only with taps", path, nantuko, riddle, AkMayFlash, &DebugNoWornTapSacs, false, false},
		{"one mana short with Path", slices.Concat(path[:3], path[5:]), nantuko, riddle, AkMayFlash, nil, false, false},
		{"emerge from an artifact", []string{offerSpawn, offerSpawn, offerTreasure, "Frogmyr Enforcer", "Swamp", "Swamp"}, "", crab, AkMayFlash, nil, true, false},
		{"bestowed, two Spawns tap for the green", []string{offerSpawn, "Island", offerSpawn, ccPath}, "", hydra, AkBestow, nil, true, false},
		{"mutation: declined for the credit", []string{offerSpawn, "Island", offerSpawn, ccPath}, "", hydra, AkBestow, &DebugBestowCreditDeclined, false, false},
		{"bestowed, one green", []string{offerSpawn, "Island", ccPath}, "", hydra, AkBestow, nil, false, false},
		{"bestowed on the freed creature", []string{offerSpawn, unicorn, ccPath}, unicorn, elk, AkBestow, nil, true, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if notSolver(PlayAllConfig(), tc.off != nil) {
				t.Skip()
			}
			sc, id, o := aeScen(t, PlayAllConfig(), append([]string{archway}, tc.board...), "hand", tc.spell)
			s := sc.s
			untapOwn(s)
			if tc.aura != "" {
				s.attachTo(s.k(), s.slotOfCard(id[tc.aura]), s.slotOfCard(id[offerSpawn]))
				s.refreshTy(s.k())
			}
			if a, ok := playAt(s, id[archway], AkActivate); !ok || !finishPlay(s, a) {
				t.Fatal("the Archway is not activated")
			}
			untapOwn(s, archway)
			if tc.off != nil {
				*tc.off = true
				defer func() { *tc.off = false }()
			}
			a, ok := playAt(s, s.objs[o].card, tc.kind)
			if ok != (tc.want || tc.back) {
				t.Fatalf("offered %v", ok)
			}
			if !ok {
				return
			}
			done, back := castAnswers(s, a, s.undos)
			if (back == 0) != tc.want || (done == 0) != tc.back {
				t.Errorf("%d ways to answer complete the cast and %d are taken back", done, back)
			}
		})
	}
}

// castAnswers plays a with every answer to seat 0's questions up to the targets, and counts the casts completed and taken back.
func castAnswers(s *State, a Action, undos uint8) (done, back int) {
	w := new(State)
	w.CopyFrom(s)
	w.Apply(a)
	var d Decision
	w.StepInto(&d)
	switch {
	case w.undos != undos:
		return 0, 1
	case d.Kind == DkNone || d.Kind == DkPriority || d.Kind == DkTarget || d.Player != 0:
		return 1, 0
	}
	for _, x := range d.Options[:d.N] {
		n, b := castAnswers(w, x, undos)
		done, back = done+n, back+b
	}
	return done, back
}
