package dirac

import (
	"slices"
	"testing"
)

const (
	selfTower  = "Phyrexian Tower"
	selfAzlask = "Azlask, the Swelling Scourge"
	selfThief  = "Thief of Existence"
	selfAura   = "Springheart Nantuko"
)

// TestTowerTakesTheAbilitysOwnSource: an activated ability doesn't need its source once it is activated (CR 113.7a, 602.2b), so
// Phyrexian Tower may take that creature for the ability's own mana. Kami of Jealous Thirst's ability costs {4}{B}. Azlask's costs
// {W}{U}{B}{R}{G}; beside Path of Annihilation Azlask first taps for one of them (CR 605.3a).
func TestTowerTakesTheAbilitysOwnSource(t *testing.T) {
	const kami, librarian, drone = "Kami of Jealous Thirst", "Mild-Mannered Librarian", "Propagator Drone" // {4}{B}, {3}{G}, {3}{G}
	const pteramander, gatekeeper = "Etherium Pteramander", "Molten Gatekeeper"                            // {6}{B}, {1} less for each other artifact
	const hart, assailant = "Burnished Hart", "Mind Drill Assailant"                                       // {3}, sacrifice it; {2}{U/B}
	for _, tc := range []struct {
		name  string
		card  string
		board []string
		off   bool     // the mutation switch
		want  bool     // offered
		asks  []string // the creatures to choose from, nil for no question
	}{
		{"Kami, three lands", kami, []string{"Swamp", "Forest", "Swamp"}, false, true, nil},
		{"Kami, left out", kami, []string{"Swamp", "Forest", "Swamp"}, true, false, nil},
		{"Kami, two lands", kami, []string{"Swamp", "Forest"}, false, false, nil},
		{"Kami or Lions", kami, []string{"Swamp", "Forest", "Swamp", "Savannah Lions"}, false, true, []string{kami, "Savannah Lions"}},
		{"Azlask, no green", selfAzlask, []string{ccPath, "Plains", "Island", "Mountain"}, false, true, nil},
		{"Azlask, no red", selfAzlask, []string{ccPath, "Plains", "Island", "Forest"}, false, true, nil},
		{"Azlask, left out", selfAzlask, []string{ccPath, "Plains", "Island", "Forest"}, true, false, nil},
		{"Azlask, no Path", selfAzlask, []string{"Plains", "Island", "Forest"}, false, false, nil},
		{"Azlask, two colours short", selfAzlask, []string{ccPath, "Plains", "Island"}, false, false, nil},
		{"Azlask or Lions", selfAzlask, []string{ccPath, "Plains", "Island", "Forest", "Savannah Lions"}, false, true, []string{selfAzlask, "Savannah Lions"}},
		{"Azlask or Thief, both tap", selfAzlask, []string{ccPath, "Plains", "Island", selfThief}, false, true, []string{selfAzlask, selfThief}},
		{"Azlask before the Tower", selfAzlask, []string{ccPath, "Plains", "Island", selfThief, "-"}, false, true, []string{selfAzlask, selfThief}},
		{"Kami, the Tower last", kami, []string{"Swamp", "Swamp", "Plains", "-"}, false, true, nil},
		{"Kami, a Treasure and the Tower last", kami, []string{"Swamp", offerTreasure, "Plains", "Savannah Lions", "-"}, false, true, []string{kami, "Savannah Lions"}},
		{"once a game", librarian, []string{"Plains", "Forest"}, false, true, nil},
		{"once a game, one land short", librarian, []string{"Forest"}, false, false, nil},
		{"the Drone", drone, []string{"Forest", "Plains"}, false, true, nil},
		{"the artifact that makes it cheaper", pteramander, []string{"Swamp", "Swamp", "Swamp", "Swamp", gatekeeper}, false, true, []string{pteramander, gatekeeper}},
		{"the same, one land short", pteramander, []string{"Swamp", "Swamp", "Swamp", gatekeeper}, false, false, nil},
		{"it sacrifices itself for its cost", hart, []string{"Swamp"}, false, false, nil},
		{"a hybrid pip the Tower makes", assailant, []string{"Plains"}, false, true, nil},
		{"a hybrid pip, one land short", assailant, nil, false, false, nil},
		{"Azlask or one of three Spawns", selfAzlask, []string{ccPath, offerSpawn, offerSpawn, offerSpawn}, false, true, []string{selfAzlask, offerSpawn}},
		{"Azlask, a Spawn or Lions", selfAzlask, []string{ccPath, "Savannah Lions", offerSpawn, offerSpawn, offerSpawn}, false, true, []string{selfAzlask, "Savannah Lions", offerSpawn}},
		{"Azlask, Thief or Spawn, all tap", selfAzlask, []string{ccPath, "Plains", selfThief, offerSpawn}, false, true, []string{selfAzlask, selfThief, offerSpawn}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if DebugSolver && tc.off {
				t.Skip("a switch of the payment the solver replaces")
			}
			DebugNoSacSelf = tc.off
			defer func() { DebugNoSacSelf = false }()
			board := append([]string{tc.card, selfTower}, tc.board...)
			if n := len(board); board[n-1] == "-" { // the Tower last: the payment comes to it after the creatures
				board = append(slices.Delete(board, 1, 2)[:n-2], selfTower)
			}
			sc, id := sacScen(t, board, nil)
			if _, ok := playAt(sc.s, id[tc.card], AkActivate); ok != tc.want {
				t.Fatalf("offered %v, want %v", ok, tc.want)
			}
			if !tc.want {
				return
			}
			picks := []string{tc.card}
			if tc.asks != nil {
				picks = slices.Clone(tc.asks)
				slices.Sort(picks)
			}
			for _, pick := range picks {
				sc, id := sacScen(t, board, nil)
				d, names := sacQuestion(t, sc, id[tc.card], AkActivate)
				if tc.asks != nil {
					if len(names) != len(picks) {
						t.Fatalf("asks about %v, want %v", names, picks)
					}
					i := slices.Index(picks, pick)
					pickNamed(t, sc, &d, names[i])
				} else if names != nil {
					t.Fatalf("asks about %v, want no question", names)
				}
				for ; d.Kind != DkPriority; sc.s.StepInto(&d) {
					sc.s.Apply(d.Options[0]) // the pip's colour
				}
				if sc.s.undos != 0 || sc.s.sp == 0 {
					t.Fatalf("with %s sacrificed the ability was taken back", pick)
				}
				if tc.asks == nil || pick == tc.card {
					rest := slices.DeleteFunc(slices.Clone(board), func(n string) bool { return n == offerTreasure })
					if g := gone(sc, rest, id); !slices.Equal(g, []string{tc.card}) {
						t.Errorf("gone: %v, want %s", g, tc.card)
					}
				}
			}
		})
	}
}

// auraScen is sacScen with a bestowed Springheart Nantuko on each of the first n permanents that aren't lands.
func auraScen(t *testing.T, board []string, n int, hand ...string) (*scen, map[string]CardID) {
	t.Helper()
	for range n {
		board = append(slices.Clone(board), selfAura)
	}
	sc, id := sacScen(t, board, hand)
	s := sc.s
	var hosts, auras []Slot
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		if s.cardAt(m.first()) == id[selfAura] {
			auras = append(auras, m.first())
		} else if s.isCreature(s.k(), m.first()) {
			hosts = append(hosts, m.first())
		}
	}
	for i, a := range auras {
		s.attachTo(s.k(), a, hosts[i])
	}
	s.refreshTy(s.k())
	return sc, id
}

// TestSacrificeFreesABestowedAura: once an Eldrazi Spawn is sacrificed for {C}, the Aura bestowed on it is a creature (CR 702.103f)
// that Phyrexian Tower can take for {B}{B}. The sacrifice is a play of its own where that leads to a new play, and nowhere else.
func TestSacrificeFreesABestowedAura(t *testing.T) {
	const condor, herigast, lions = "Arcbound Condor", "Herigast, Erupting Nullkite", "Savannah Lions" // {2}{B}{B}, emerge {6}{R}{R}
	for _, tc := range []struct {
		name  string
		card  string
		kind  ActionKind
		board []string
		auras int
		off   bool
		now   bool // offered at once
		sacs  int  // the Spawns to sacrifice first, 0 for no such play
	}{
		{"Forest, Spawn, freed Nantuko", condor, AkCast, []string{selfTower, "Forest", offerSpawn}, 1, false, false, 1},
		{"left out", condor, AkCast, []string{selfTower, "Forest", offerSpawn}, 1, true, false, 0},
		{"no Aura", condor, AkCast, []string{selfTower, "Forest", offerSpawn}, 0, false, false, 0},
		{"one land short", condor, AkCast, []string{selfTower, offerSpawn}, 1, false, false, 0},
		{"another creature for the Tower", condor, AkCast, []string{selfTower, "Forest", offerSpawn, lions}, 1, false, true, 0},
		{"emerge, one Aura is the sacrifice, the other the Tower's", herigast, AkMayFlash, []string{selfTower, "Mountain", "Mountain", offerSpawn, offerSpawn}, 2, false, true, 0},
		{"emerge, one Mountain short", herigast, AkMayFlash, []string{selfTower, "Mountain", offerSpawn, offerSpawn}, 2, false, false, 0},
		{"emerge, no Tower", herigast, AkMayFlash, []string{"Mountain", "Mountain", "Mountain", "Mountain", offerSpawn, offerSpawn}, 2, false, true, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if DebugSolver && tc.off {
				t.Skip("a switch of the payment the solver replaces")
			}
			DebugNoFreedHosts = tc.off
			defer func() { DebugNoFreedHosts = false }()
			sc, id := auraScen(t, tc.board, tc.auras, tc.card)
			s := sc.s
			act, ok := playAt(s, id[tc.card], tc.kind)
			if DebugSolver && ok && tc.sacs > 0 && stDone(s, act, func(int) int { return 0 }) {
				return // the solver's payment frees the Aura and takes it, inside the cast
			}
			if ok != tc.now {
				t.Fatalf("offered %v, want %v", ok, tc.now)
			}
			for i := range tc.sacs {
				if act, ok = playAt(s, id[offerSpawn], AkActivate); !ok {
					t.Fatalf("sacrifice %d isn't offered", i+1)
				}
				s.Apply(act)
				if act, ok = playAt(s, id[tc.card], tc.kind); ok != (i == tc.sacs-1) {
					t.Fatalf("after %d sacrifices offered %v", i+1, ok)
				}
			}
			if tc.sacs == 0 && !ok {
				if _, ok := playAt(s, id[offerSpawn], AkActivate); ok && !DebugSacMana {
					t.Fatal("the sacrifice is offered, but leads to nothing")
				}
				return
			}
			if !finishPlay(s, act) {
				t.Fatal("the spell was taken back")
			}
		})
	}
}

// TestBestowSparesTheOnlyCreature: Nyxborn Hydra bestowed (X{G}{G}) on an Eldrazi Spawn, the only creature: a Forest and a Treasure
// pay, and the Spawn is left alone (CR 601.2g, 702.103b). The plan the menu read first took the Spawn as well, for a larger X.
func TestBestowSparesTheOnlyCreature(t *testing.T) {
	const hydra = "Nyxborn Hydra"
	for _, tc := range []struct {
		name  string
		board []string
		want  bool
	}{
		{"Forest, Treasure, Spawn", []string{"Forest", offerTreasure, offerSpawn}, true},
		{"Spawn first", []string{"Forest", offerSpawn, offerTreasure}, true},
		{"two Treasures", []string{offerTreasure, offerTreasure, offerSpawn}, true},
		{"two Forests", []string{"Forest", offerSpawn, "Forest"}, true},
		{"one {G}", []string{"Forest", offerSpawn, offerSpawn}, false},
		{"no creature", []string{"Forest", offerTreasure}, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			sc, id := sacScen(t, tc.board, []string{hydra})
			s := sc.s
			act, ok := playAt(s, id[hydra], AkBestow)
			if ok != tc.want {
				t.Fatalf("bestow offered %v, want %v", ok, tc.want)
			}
			if !ok {
				return
			}
			s.Apply(act)
			var d Decision
			for s.StepInto(&d); d.Kind != DkPriority; s.StepInto(&d) {
				s.Apply(d.Options[0]) // X = 0 first
			}
			if s.undos != 0 || s.sp != 1 {
				t.Fatal("the bestowed cast was taken back")
			}
			if g := gone(sc, []string{offerSpawn}, id); len(g) != 0 {
				t.Error("the Spawn was sacrificed for mana that the others make")
			}
		})
	}
}

// TestTowerTakesWhatMadeTheCastCheaper: a spell's total cost is fixed before any mana is made (CR 601.2f, 601.2g), so the creature
// that made it cheaper can be Phyrexian Tower's sacrifice.
func TestTowerTakesWhatMadeTheCastCheaper(t *testing.T) {
	const familiar, enforcer, gatekeeper = "Refurbished Familiar", "Frogmyr Enforcer", "Molten Gatekeeper" // {3}{B} and {7}, affinity for artifacts
	const tutor, mentor, lions = "Grim Tutor", "Stormcatch Mentor", "Savannah Lions"                       // {1}{B}{B}, {1} less for sorceries
	const eaten, sprite, downdraft, krrik = "Eaten Alive", "Mocking Sprite", "Dire Downdraft", "K'rrik, Son of Yawgmoth"
	for _, tc := range []struct {
		name  string
		card  string
		board []string
		off   bool
		want  bool
		asks  int // the creatures to choose from, 0 for no question
	}{
		{"Familiar", familiar, []string{selfTower, "Island", gatekeeper}, false, true, 0},
		{"left out", familiar, []string{selfTower, "Island", gatekeeper}, true, false, 0},
		{"the Tower last", familiar, []string{gatekeeper, "Swamp", selfTower}, false, true, 0},
		{"no land beside the Tower", familiar, []string{selfTower, gatekeeper}, false, false, 0},
		{"either creature", familiar, []string{selfTower, gatekeeper, lions, "Swamp"}, false, true, 2},
		{"Enforcer", enforcer, []string{selfTower, "Swamp", "Swamp", gatekeeper, gatekeeper, gatekeeper}, false, true, 3},
		{"Enforcer, one land short", enforcer, []string{selfTower, "Swamp", gatekeeper, gatekeeper, gatekeeper}, false, false, 0},
		{"the sorcery's Mentor", tutor, []string{selfTower, mentor}, false, true, 0},
		{"no Mentor", tutor, []string{selfTower, lions}, false, false, 0},
		{"one creature can't pay two costs", eaten, []string{selfTower, sprite}, false, false, 0}, // {B}, sacrifice a creature or pay {3}{B}
		{"a price that waits for the target", downdraft, []string{selfTower, mentor, "Island"}, false, true, 0},
		{"2 life for the {B}", familiar, []string{selfTower, krrik, gatekeeper}, false, true, 2},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if DebugSolver && tc.off {
				t.Skip("a switch of the payment the solver replaces")
			}
			DebugNoSacSelf = tc.off
			defer func() { DebugNoSacSelf = false }()
			sc, id := sacScen(t, tc.board, []string{tc.card})
			sc.perm(id[lions], 1) // a target
			act, ok := playAt(sc.s, id[tc.card], AkCast)
			if ok != tc.want {
				t.Fatalf("offered %v, want %v", ok, tc.want)
			}
			for i := range max(tc.asks, 1) {
				if !ok {
					return
				}
				s := new(State)
				s.CopyFrom(sc.s)
				s.Apply(act)
				var d Decision
				asks := 0
				for s.StepInto(&d); d.Kind != DkPriority; s.StepInto(&d) {
					o := d.Options[0]
					if d.Sub == ChCostSacrifice {
						asks, o = int(d.N), d.Options[i]
					}
					s.Apply(o)
				}
				if s.undos != 0 || s.sp == 0 {
					t.Fatalf("choice %d: the cast was taken back", i)
				}
				if DebugSolver && tc.name == "Enforcer" && asks == 0 {
					break // three alike: the solver doesn't ask which
				}
				if asks != tc.asks {
					t.Fatalf("asks about %d creatures, want %d", asks, tc.asks)
				}
			}
		})
	}
}

// TestTowerBesideSolarTransformer: Solar Transformer ({T}: {C}; {T}, pay {E}: one mana of any colour) gives the colour that a play
// owes and Phyrexian Tower the rest: from the ability's own source (CR 113.7a, 602.2b) or, for a spell with improvise, from a creature
// that would otherwise be sacrificed for its own {C}.
func TestTowerBesideSolarTransformer(t *testing.T) {
	const drone, imskir, kappa = "Propagator Drone", "Imskir Iron-Eater", "Kappa Cannoneer"                    // {3}{G}; {3}{R}, sacrifice an artifact; {5}{U}
	const solar, pick, lions, wombat = "Solar Transformer", "Goldvein Pick", "Savannah Lions", "Cursed Wombat" // ({2}{B}{G})
	for _, tc := range []struct {
		name   string
		card   string
		board  []string
		energy uint8
		off    bool // the mutation switch
		want   bool
	}{
		{"Drone", drone, []string{drone, selfTower, solar, "Swamp"}, 1, false, true},
		{"Drone, left out", drone, []string{drone, selfTower, solar, "Swamp"}, 1, true, false},
		{"Drone, no energy", drone, []string{drone, selfTower, solar, "Swamp"}, 0, false, false},
		{"Drone, one land short", drone, []string{drone, selfTower, solar}, 1, false, false},
		{"Imskir", imskir, []string{imskir, selfTower, solar, "Plains"}, 1, false, true},
		{"Imskir, no energy", imskir, []string{imskir, selfTower, solar, "Plains"}, 0, false, false},
		{"Kappa with a Spawn", kappa, []string{selfTower, solar, "Swamp", offerSpawn, "Forest", pick}, 1, false, true},
		{"Kappa with a Spawn, no energy", kappa, []string{selfTower, solar, "Swamp", offerSpawn, "Forest", pick}, 0, false, false},
		{"Kappa, two Transformers", kappa, []string{pick, "Swamp", lions, selfTower, solar, solar}, 1, false, true},
		{"Kappa, two Transformers, left out", kappa, []string{pick, "Swamp", lions, selfTower, solar, solar}, 1, true, false},
		{"Kappa, mana to spare", kappa, []string{lions, selfTower, solar, pick, "Forest", "Swamp", "Frogmyr Enforcer"}, 1, false, true},
		{"hybrid pips", "Drowner of Truth", []string{selfTower, lions, solar, solar, solar, "Swamp", "Plains"}, 2, false, true},
		{"hybrid pips, one energy", "Drowner of Truth", []string{selfTower, lions, solar, solar, solar, "Swamp", "Plains"}, 1, false, false},
		{"Drone beside a Sage", drone, []string{drone, selfTower, solar, "Sage of the Unknowable"}, 1, false, true},
		{"Drone beside a Sage, no energy", drone, []string{drone, selfTower, solar, "Sage of the Unknowable"}, 0, false, false},
		{"life for {B}", wombat, []string{solar, selfTower, wombat, "K'rrik, Son of Yawgmoth"}, 1, false, true},
		{"life for {B}, no energy", wombat, []string{solar, selfTower, wombat, "K'rrik, Son of Yawgmoth"}, 0, false, false},
		{"a price that depends on the target", "Dire Downdraft", []string{selfTower, solar, "Stormcatch Mentor"}, 1, false, true},
		{"the same, no energy", "Dire Downdraft", []string{selfTower, solar, "Stormcatch Mentor"}, 0, false, false},
		{"Kappa, two Transformers, one short", kappa, []string{pick, lions, selfTower, solar, solar}, 1, false, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if notSolver(PlayAllConfig(), tc.off) {
				t.Skip()
			}
			DebugNoSacEnergy = tc.off
			defer func() { DebugNoSacEnergy = false }()
			kind, hand := AkActivate, "Forest"
			if tc.card != drone && tc.card != imskir && tc.card != wombat {
				kind, hand = AkCast, tc.card
			}
			sc, id, _ := aeScen(t, PlayAllConfig(), tc.board, "hand", hand)
			s := sc.s
			s.g.energy[0] = tc.energy
			a, ok := playAt(s, id[tc.card], kind)
			if ok != tc.want {
				t.Fatalf("offered %v, want %v", ok, tc.want)
			}
			if ok && !castThrough(s, a) {
				t.Fatal("offered and taken back")
			}
		})
	}
}

// TestSolarTransformerKeepsItsEnergy: where other mana pays every colour, Solar Transformer taps for {C} and no {E} is spent, also
// beside mana that only abilities may use.
func TestSolarTransformerKeepsItsEnergy(t *testing.T) {
	const loot = "Loot, Exuberant Explorer" // {4}{G}{G}, {T}
	sc, id, _ := aeScen(t, PlayAllConfig(), []string{loot, selfTower, "Solar Transformer", "Sage of the Unknowable", "Forest", "Forest"}, "hand", "Forest")
	s := sc.s
	s.g.energy[0] = 1
	a, ok := playAt(s, id[loot], AkActivate)
	if !ok {
		t.Fatal("not offered")
	}
	w := new(State)
	w.CopyFrom(s)
	if !finishPlay(w, a) || w.g.energy[0] != 1 {
		t.Errorf("the play leaves %d energy, want 1", w.g.energy[0])
	}
}
