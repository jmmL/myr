package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

const neutralArena = "Arena of Glory" // "{T}: Add {R}." and "{R}, {T}, Exert this land: Add {R}{R}."

// neutralScen is sacScen with life and energy for player 0, and the bots' way of paying (Config.PlanFees) on or off.
func neutralScen(t *testing.T, board, hand []string, life int16, energy uint8, bots bool) (*scen, map[string]CardID) {
	t.Helper()
	sc, id := sacScen(t, board, hand)
	sc.s.SetPlanFees(bots)
	sc.s.pl[0].life, sc.s.g.energy[0] = life, energy
	return sc, id
}

// TestCastsBesideTwoArenas: casts that the lands pay for (CR 601.2g) beside two or three Arenas of Glory and a Phyrexian Tower. The
// search for each used all of its nodes on the ways to exert the Arenas. The bots leave those out (dropNeutralFilts). The
// comparison with gorge keeps them, and then needs gorge's second order (feeOrderFallback) and its count of nodes (fixedColourAb).
func TestCastsBesideTwoArenas(t *testing.T) {
	const riddle, krrik, deluge = "Twisted Riddlekeeper", "K'rrik, Son of Yawgmoth", "Toxic Deluge"
	const transformer = "Solar Transformer"
	for _, tc := range []struct {
		name   string
		card   string
		board  []string
		life   int16
		energy uint8
		want   bool
	}{
		{"Riddlekeeper for eight", riddle, []string{selfTower, neutralArena, neutralArena, "Mountain", "Swamp", "Island", transformer, "Molten Gatekeeper"}, 20, 3, true},
		{"Riddlekeeper, two lands short", riddle, []string{selfTower, neutralArena, neutralArena, "Swamp", transformer, "Molten Gatekeeper"}, 20, 3, false},
		{"K'rrik at 2 life", krrik, []string{selfTower, "Barbarian Ring", neutralArena, neutralArena, "Swamp", transformer, "Six"}, 2, 6, true},
		{"K'rrik without the Tower", krrik, []string{"Barbarian Ring", neutralArena, neutralArena, "Swamp", transformer, "Six"}, 2, 6, false},
		{"Toxic Deluge", deluge, []string{selfTower, "Forest", neutralArena, neutralArena, "Mountain", neutralArena, "Forest", "Skittering Precursor"}, 20, 0, true},
		{"Toxic Deluge, nothing to sacrifice", deluge, []string{selfTower, "Forest", neutralArena, neutralArena, "Mountain", neutralArena, "Forest"}, 20, 0, false},
	} {
		for _, bots := range []bool{true, false} {
			name := tc.name + ", comparison"
			if bots {
				name = tc.name + ", bots"
			}
			t.Run(name, func(t *testing.T) {
				sc, id := neutralScen(t, tc.board, []string{tc.card}, tc.life, tc.energy, bots)
				if _, ok := playAt(sc.s, id[tc.card], AkCast); ok != tc.want {
					t.Fatalf("offered %v, want %v", ok, tc.want)
				}
			})
		}
	}
}

// TestArenaExertAsksNoColour: in the comparison with gorge, exerting an Arena is one node of the search and not two: it makes {R}{R},
// so gorge asks for no colour. With a node more for each, K'rrik was paid for by another set of lands than gorge's, a Barbarian Ring
// among them, instead of by the Phyrexian Tower's {B}{B} and life.
func TestArenaExertAsksNoColour(t *testing.T) {
	const krrik = "K'rrik, Son of Yawgmoth"
	for _, off := range []bool{false, true} {
		DebugFiltFixedAsks = off
		sc, id := neutralScen(t, []string{selfTower, "Barbarian Ring", neutralArena, neutralArena, "Swamp", "Solar Transformer", "Six"}, []string{krrik}, 2, 6, false)
		a, ok := playAt(sc.s, id[krrik], AkCast)
		if ok {
			sc.s.Apply(a)
			var d Decision
			sc.s.StepInto(&d)
		}
		DebugFiltFixedAsks = false
		if like := ok && sc.s.pl[0].life == 2 && sc.s.pl[0].pool == ([kop.NumManaKinds]uint8{kop.B: 2}); like == off {
			t.Errorf("switch %v: offered %v, life %d, pool %v", off, ok, sc.s.pl[0].life, sc.s.pl[0].pool)
		}
	}
}

// TestNoArenaExertedForNothing: Eladamri, Korvecdal's {1}{G}{G} under Path of Annihilation takes three taps. No Arena is exerted
// for it and nothing is left floating. With the exert in the search, up to eight sources were used.
func TestNoArenaExertedForNothing(t *testing.T) {
	const eladamri = "Eladamri, Korvecdal"
	for _, tc := range []struct {
		name  string
		board []string
		keep  bool // the mutation switch
		waste bool
	}{
		{"three Arenas", []string{"Twisted Landscape", "Barbarian Ring", "Contaminated Landscape", selfTower, neutralArena, neutralArena, neutralArena, ccPath, offerSpawn, offerSpawn}, false, false},
		{"two Arenas", []string{"Barbarian Ring", neutralArena, neutralArena, ccPath, offerSpawn, offerSpawn}, false, false},
		{"three Arenas, exerts kept", []string{"Twisted Landscape", "Barbarian Ring", "Contaminated Landscape", selfTower, neutralArena, neutralArena, neutralArena, ccPath, offerSpawn, offerSpawn}, true, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if DebugSolver && tc.keep {
				t.Skip("a switch of the payment the solver replaces")
			}
			DebugKeepNeutralFilts = tc.keep
			defer func() { DebugKeepNeutralFilts = false }()
			sc, id := neutralScen(t, tc.board, []string{eladamri}, 20, 0, true)
			neutralPlay(t, sc, id[eladamri], AkCast)
			if waste := sc.s.pl[0].pool != ([kop.NumManaKinds]uint8{}); waste != tc.waste {
				t.Errorf("pool %v left, want waste %v", sc.s.pl[0].pool, tc.waste)
			}
		})
	}
}

// neutralPlay makes the play of card c and takes the first answer of each question until the next priority.
func neutralPlay(t *testing.T, sc *scen, c CardID, kind ActionKind) {
	t.Helper()
	a, ok := playAt(sc.s, c, kind)
	if !ok {
		t.Fatalf("%s isn't offered", sc.k.t.Cards[c].Name)
	}
	sc.s.Apply(a)
	var d Decision
	for sc.s.StepInto(&d); d.Kind != DkPriority && d.Kind != DkNone; sc.s.StepInto(&d) {
		sc.s.Apply(d.Options[0])
	}
}

// TestRingTappedForGrantDealsDamage: Barbarian Ring's "{T}: Add {R}. This land deals 1 damage to you." hurts (CR 605.3b) when the
// search for a play under Path of Annihilation taps it for an Arena's {R}, too.
func TestRingTappedForGrantDealsDamage(t *testing.T) {
	if DebugSolver {
		t.Skip("the solver leaves the Ring alone")
	}
	const eladamri, ring = "Eladamri, Korvecdal", "Barbarian Ring"
	board := []string{"Twisted Landscape", ring, "Contaminated Landscape", selfTower, neutralArena, neutralArena, neutralArena, "Island", ccPath, offerSpawn, offerSpawn}
	for _, off := range []bool{false, true} {
		DebugKeepNeutralFilts, DebugGrantPainFree = true, off // (without the exert the bots don't tap the Ring at all)
		func() {
			defer func() { DebugKeepNeutralFilts, DebugGrantPainFree = false, false }()
			sc, id := neutralScen(t, board, []string{eladamri}, 20, 0, true)
			neutralPlay(t, sc, id[eladamri], AkCast)
			tapped := false
			for m := sc.s.ctrlM[0]; m.any(); m = m.rest() {
				tapped = tapped || sc.s.cardAt(m.first()) == id[ring] && sc.s.perms[m.first()].flags&pfTapped != 0
			}
			want := int16(20)
			if tapped && !off {
				want = 19
			}
			if !tapped || sc.s.pl[0].life != want {
				t.Errorf("switch %v: Ring tapped %v, life %d, want tapped and %d", off, tapped, sc.s.pl[0].life, want)
			}
		}()
	}
}

// TestNeutralFiltKeptWithRestrictedMana: the exert turns {R} that only some plays may spend into {R}{R} for any (CR 106.6), so with
// such mana floating it stays in the search. Secluded Courtyard's own can't pay for a land's ability, so the land alone keeps nothing.
func TestNeutralFiltKeptWithRestrictedMana(t *testing.T) {
	const courtyard = "Secluded Courtyard"
	sc, id := neutralScen(t, []string{neutralArena, "Mountain", courtyard}, nil, 20, 0, true)
	s := sc.s
	at := func(name string) Slot {
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			if s.cardAt(m.first()) == id[name] {
				return m.first()
			}
		}
		t.Fatalf("no %s", name)
		return NoSlot
	}
	has := func() bool { return s.scriptFilt(sc.k, 0).has(at(neutralArena)) }
	if has() {
		t.Error("the bots' search holds the exert")
	}
	s.SetPlanFees(false)
	if !has() {
		t.Error("the comparison's search lacks the exert")
	}
	s.SetPlanFees(true)
	if ra := s.ownRestrAb(sc.k, at(courtyard)); ra == nil || !s.floatRestrAb(sc.k, 0, at(courtyard), ra, kop.R, 1) {
		t.Fatal("no restricted {R}")
	}
	if !has() {
		t.Error("the bots' search lacks the exert beside restricted {R}")
	}
}

// TestAzlaskTapsItselfAmongSpawns: Azlask's {W}{U}{B}{R}{G} beside Path of Annihilation ("Creatures you control have "{T}: Add one
// mana of any color."") takes five taps, Azlask's own among them (CR 602.5a: the ability itself has no {T}). An Eldrazi Spawn's {C}
// pays for none of it, and trying it ended the search before it came to the five.
func TestAzlaskTapsItselfAmongSpawns(t *testing.T) {
	spawns := func(n int, first ...string) []string {
		for ; n > 0; n-- {
			first = append(first, offerSpawn)
		}
		return first
	}
	for _, tc := range []struct {
		name  string
		board []string
		off   bool
		want  bool
	}{
		{"four Spawns", spawns(4, ccPath, selfAzlask), false, true},
		{"the Commander first", spawns(3, "Spawn-Gang Commander", ccPath, selfAzlask), false, true},
		{"seven Spawns", spawns(7, ccPath, selfAzlask), false, true},
		{"three Spawns", spawns(3, ccPath, selfAzlask), false, false},
		{"no Path", spawns(5, selfAzlask), false, false},
		{"four Spawns, left out", spawns(4, ccPath, selfAzlask), true, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if DebugSolver && tc.off {
				t.Skip("a switch of the payment the solver replaces")
			}
			DebugNoGrantLean = tc.off
			defer func() { DebugNoGrantLean = false }()
			sc, id := neutralScen(t, tc.board, nil, 20, 0, true)
			if _, ok := playAt(sc.s, id[selfAzlask], AkActivate); ok != tc.want {
				t.Fatalf("offered %v, want %v", ok, tc.want)
			}
			if !tc.want {
				return
			}
			n := sc.s.ctrlM[0].count()
			neutralPlay(t, sc, id[selfAzlask], AkActivate)
			if sc.s.sp != 1 || sc.s.pl[0].pool != ([kop.NumManaKinds]uint8{}) || sc.s.ctrlM[0].count() != n {
				t.Errorf("stack %d, pool %v, %d of %d permanents left", sc.s.sp, sc.s.pl[0].pool, sc.s.ctrlM[0].count(), n)
			}
		})
	}
}

// TestBreyaBesideArenasAndDryad: Breya, Etherium Shaper's {W}{U}{B}{R} beside two or three Arenas of Glory, a Phyrexian Tower and
// Nightshade Dryads. The bots are offered it where the mana is there. The comparison with gorge needs gorge's second order of the
// search for that, too, and gorge's questions for a Dryad, "{T}: Add {C}." before "{T}: Add one mana of any color.": beside two
// Dryads gorge spends its nodes on the {C} and doesn't offer Breya, so the comparison must not either.
func TestBreyaBesideArenasAndDryad(t *testing.T) {
	const breya, dryad = "Breya, Etherium Shaper", "Nightshade Dryad"
	for _, tc := range []struct {
		name  string
		board []string
		bots  bool
		off   bool // the mutation switch
		want  bool
	}{
		{"bots", []string{dryad, dryad, selfTower, "Mountain", neutralArena, neutralArena}, true, false, true},
		{"bots, one colour short", []string{dryad, selfTower, "Mountain", neutralArena, neutralArena}, true, false, false},
		{"comparison", []string{dryad, dryad, selfTower, "Mountain", neutralArena, neutralArena}, false, false, false},
		{"comparison, one question", []string{dryad, dryad, selfTower, "Mountain", neutralArena, neutralArena}, false, true, true},
		{"comparison, the last run's colours", []string{dryad, dryad, neutralArena, selfTower, neutralArena, neutralArena}, false, false, true},
		{"comparison, a Dryad after the Tower", []string{dryad, neutralArena, selfTower, dryad, neutralArena, neutralArena}, false, false, true},
		{"comparison, lands and two Dryads", []string{dryad, dryad, selfTower, neutralArena, neutralArena}, false, false, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			DebugFundAnyOneAsk = tc.off
			defer func() { DebugFundAnyOneAsk = false }()
			sc, id := neutralScen(t, tc.board, []string{breya}, 20, 0, tc.bots)
			if _, ok := playAt(sc.s, id[breya], AkCast); ok != tc.want {
				t.Errorf("offered %v, want %v", ok, tc.want)
			}
		})
	}
}
