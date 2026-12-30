package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

const offerSpawn, offerTreasure = "c_0_1_eldrazi_spawn_sac", "c_a_treasure_sac"

// offerScen builds p0's battlefield (in entry order), hand and graveyard from
// card names of the fdnblbmh3 set, in p0's main phase.
func offerScen(t *testing.T, cfg Config, board, hand, grave []string) (*scen, map[string]CardID) {
	t.Helper()
	return offerScenIn(t, cardsettest.Set(t, "fdnblbmh3"), cfg, board, hand, grave)
}

// offerScenIn is offerScen with the cards of set.
func offerScenIn(t *testing.T, set cardset.Set, cfg Config, board, hand, grave []string) (*scen, map[string]CardID) {
	t.Helper()
	deck := []cardset.Entry{{Name: "Forest", Count: 20}}
	seen := map[string]bool{"Forest": true}
	for _, n := range []string{"Spawn-Gang Commander", "Goldvein Pick"} { // (the two bring the tokens)
		if _, ok := set.Lookup(n); ok {
			deck, seen[n] = append(deck, cardset.Entry{Name: n, Count: 1}), true
		}
	}
	for _, zone := range [][]string{board, hand, grave} {
		for _, n := range zone {
			if !seen[n] && n != offerSpawn && n != offerTreasure {
				deck = append(deck, cardset.Entry{Name: n, Count: 1})
			}
			seen[n] = true
		}
	}
	tbl, _, _, err := set.Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for c := range tbl.Cards {
		if _, ok := id[tbl.Cards[c].Name]; !ok {
			id[tbl.Cards[c].Name] = CardID(c)
		}
	}
	for n := range seen {
		if _, ok := id[n]; !ok {
			t.Skipf("%s is not in the table", n)
		}
	}
	sc := newScenTableLib(t, tbl, id["Forest"], cfg)
	for _, n := range board {
		o := sc.perm(id[n], 0)
		if tbl.Cards[id[n]].Types&kop.TToken != 0 || n == offerSpawn {
			sc.s.objs[o].of |= ofToken
		}
	}
	for _, n := range hand {
		sc.hand(id[n], 0)
	}
	for _, n := range grave {
		sc.grave(id[n], 0, 1)
	}
	return sc, id
}

// TestOfferAllBoards plays every option of boards on which an added play once
// crashed the engine, never completed, or was underpaid (exp 249's review):
// with random answers none may panic, and no added play may be taken back.
func TestOfferAllBoards(t *testing.T) {
	for _, b := range []struct {
		name               string
		board, hand, grave []string
		sick               bool // the Eldrazi Spawns
	}{
		{"Kappa Cannoneer beside Clement", []string{"Clement, the Worrywort", "Island", "Island", "Forest", "Forest", "Forest"}, []string{"Kappa Cannoneer"}, nil, false},
		{"Phlage beside Three Tree Mascot", []string{"Three Tree Mascot", "Mountain", "Plains", "Path of Annihilation", offerSpawn}, nil,
			[]string{"Phlage, Titan of Fire's Fury", "Forest", "Forest", "Forest", "Forest", "Forest"}, true},
		{"Fiend Artisan beside Phyrexian Tower", []string{"Phyrexian Tower", offerSpawn, "Swamp", "Fiend Artisan"}, nil, nil, false},
		{"Fiend Artisan beside a Spawn", []string{"Fiend Artisan", offerSpawn, "Swamp"}, nil, nil, false},
		{"Frogmite under Muldrotha", []string{"Goldvein Pick", offerTreasure, "Muldrotha, the Gravetide", "Island"}, nil, []string{"Frogmite"}, false},
		{"Kappa Cannoneer by a sick Spawn", []string{"Forest", "Forest", "Forest", "Forest", "Barkform Harvester", "Path of Annihilation", offerSpawn}, []string{"Kappa Cannoneer"}, nil, true},
		{"Fishing Pole on a Spawn", []string{offerSpawn, "Fishing Pole", "Forest"}, nil, nil, false},
	} {
		t.Run(b.name, func(t *testing.T) {
			cfg := PlayAllConfig()
			cfg.NoElide = true
			sc, id := offerScen(t, cfg, b.board, b.hand, b.grave)
			s := sc.s
			if b.sick {
				for m := s.ctrlM[0]; m.any(); m = m.rest() {
					if s.cardAt(m.first()) == id[offerSpawn] {
						s.perms[m.first()].flags |= pfSick
					}
				}
			}
			var d, f Decision
			w := new(State)
			w.CopyFrom(s)
			w.offerM = 0
			w.SetPlanFees(false)
			w.StepInto(&f)
			s.StepInto(&d)
			plain := coverOpts(&f)
			r := coverRNG(249)
			for _, a := range d.Options[:d.N] {
				if plain[a] {
					continue
				}
				done, back, sickTap := 0, 0, 0
				for try := 0; try < 400; try++ {
					w.CopyFrom(s)
					w.Apply(a)
					undos := w.undos
					for i := 0; i < 80; i++ {
						w.StepInto(&f)
						if f.Kind == DkPriority || f.Kind == DkNone {
							break
						}
						w.Apply(f.Options[r.n(int(f.N))])
					}
					if w.undos != undos {
						back++
						continue
					}
					done++
					for m := w.ctrlM[0]; m.any(); m = m.rest() {
						if sl := m.first(); w.perms[sl].flags&(pfSick|pfTapped) == pfSick|pfTapped {
							sickTap++
						}
					}
				}
				t.Logf("%s kind %d mode %d: %d completed, %d taken back, %d with a sick creature tapped",
					sc.k.t.Cards[s.objs[Obj(a.Source())].card].Name, a.Kind(), a.Mode(), done, back, sickTap)
				if back > 0 || sickTap > 0 {
					t.Error("an added play failed")
				}
			}
		})
	}
}

// TestNoPlanNoPanic: with OfferAll off, Kappa Cannoneer ({5}{U}) beside Clement,
// the Worrywort and five lands used to end in a panic, "autopay found no plan",
// in the improvise plan. The cast completes, all six sources tapped for it.
func TestNoPlanNoPanic(t *testing.T) {
	sc, id := offerScen(t, PlayConfig(), []string{"Clement, the Worrywort", "Island", "Island", "Forest", "Forest", "Forest"},
		[]string{"Kappa Cannoneer"}, nil)
	w, r, done := new(State), coverRNG(249), 0
	var d Decision
	for try := 0; try < 400; try++ {
		w.CopyFrom(sc.s)
		cast := false
		for i := 0; i < 25; i++ {
			w.StepInto(&d)
			if d.Kind == DkNone || cast && d.Kind == DkPriority {
				break
			}
			a := d.Options[r.n(int(d.N))]
			if d.Kind == DkPriority && a.Kind() == AkPass {
				break
			}
			cast = cast || w.objs[Obj(a.Source())].card == id["Kappa Cannoneer"]
			w.Apply(a)
		}
		if !cast {
			continue
		}
		done++
		untapped := 0
		for m := w.ctrlM[0]; m.any(); m = m.rest() {
			if sl := m.first(); w.cardAt(sl) != id["Kappa Cannoneer"] && w.perms[sl].flags&pfTapped == 0 {
				untapped++
			}
		}
		if untapped != 0 || w.undos != sc.s.undos {
			t.Fatalf("try %d: %d sources untapped, %d casts taken back", try, untapped, w.undos-sc.s.undos)
		}
	}
	if done == 0 {
		t.Error("Kappa Cannoneer was never cast")
	}
}

// offeredAction is p0's option of s with kind and card, false when it is not on
// the menu.
func offeredAction(s *State, d *Decision, ok func(a Action) bool) (Action, bool) {
	s.StepInto(d)
	for _, a := range d.Options[:d.N] {
		if ok(a) {
			return a, true
		}
	}
	if DebugSolver && s.offerAll(s.prio) && d.Kind == DkPriority {
		if a, found := soloFirst(s, d, ok, 3); found {
			s.StepInto(d)
			return a, true
		}
	}
	return Action(0), false
}

// TestOfferAllEmergeSacrifices: the emerge sacrifice may be any artifact whose
// reduced cost the lands pay, not only the one of the largest mana value (CR
// 702.119b, 702.119c). Crabomination's {5}{B}{B} beside artifacts of mana value 1
// and 2: six Swamps pay with either gone, five only with the larger one, four
// with neither.
func TestOfferAllEmergeSacrifices(t *testing.T) {
	for lands, want := range map[int]int{6: 2, 5: 1, 4: 0} {
		board := []string{"Vexing Bauble", "Goldvein Pick"}
		for i := 0; i < lands; i++ {
			board = append(board, "Swamp")
		}
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, board, []string{"Crabomination"}, nil)
		var d Decision
		a, ok := offeredAction(sc.s, &d, func(a Action) bool { return a.Kind() == AkMayFlash })
		if ok != (want > 0) {
			t.Errorf("%d Swamps: emerge offered %v", lands, ok)
			continue
		}
		if !ok {
			continue
		}
		sc.s.Apply(a)
		sc.s.StepInto(&d)
		if d.Sub != ChCostSacrifice || int(d.N) != want {
			t.Errorf("%d Swamps: %d sacrifices offered (question %d), want %d", lands, d.N, d.Sub, want)
			continue
		}
		pick := sc.s.objs[Obj(d.Options[0].Source())].card // the Bauble when both are listed
		undos := sc.s.undos
		sc.s.Apply(d.Options[0])
		sc.s.StepInto(&d)
		tapped := 0
		for m := sc.s.ctrlM[0]; m.any(); m = m.rest() {
			if sc.s.perms[m.first()].flags&pfTapped != 0 {
				tapped++
			}
		}
		if sc.s.undos != undos || tapped != lands || sc.s.sp != 1 {
			t.Errorf("%d Swamps, sacrificing card %d (Bauble is %d): %d lands tapped, %d on the stack, taken back %v",
				lands, pick, id["Vexing Bauble"], tapped, sc.s.sp, sc.s.undos != undos)
		}
	}
}

// TestEmergeSacPaysOnce: a Treasure or an Eldrazi Spawn makes its mana by being
// sacrificed, so it pays mana or is the emerge sacrifice, never both (CR
// 601.2h, 702.119c); a Worn Powerstone taps for {C}{C} and is sacrificed after.
// want counts the sacrifices offered, 0 when emerge is not offered; the first
// is then paid in full by tapped permanents.
func TestEmergeSacPaysOnce(t *testing.T) {
	const herigast = "Herigast, Erupting Nullkite"
	for _, c := range []struct {
		name         string
		board        []string
		lands        int
		card         string
		want, tapped int
	}{
		{"Treasure, six lands", []string{offerTreasure}, 6, "Crabomination", 0, 0},
		{"Treasure, seven lands", []string{offerTreasure}, 7, "Crabomination", 1, 7},
		{"two Treasures, six lands", []string{offerTreasure, offerTreasure}, 6, "Crabomination", 2, 6},
		{"two Treasures, five lands", []string{offerTreasure, offerTreasure}, 5, "Crabomination", 0, 0},
		{"Powerstone, four lands", []string{"Worn Powerstone"}, 4, "Crabomination", 1, 4},
		// one Spawn taps and is sacrificed for mana, the other taps and is the emerge sacrifice
		{"two Spawns that tap for any colour, four lands", []string{"Path of Annihilation", offerSpawn, offerSpawn}, 4, "Twisted Riddlekeeper", 1, 4},
		{"two Spawns that tap for any colour, three lands", []string{"Path of Annihilation", offerSpawn, offerSpawn}, 3, "Twisted Riddlekeeper", 0, 0},
		{"Spawn, two lands", []string{herigast, offerSpawn}, 2, "Vampire Nighthawk", 1, 2},
		{"Spawn, three lands", []string{herigast, offerSpawn}, 3, "Vampire Nighthawk", 2, 2},
	} {
		for _, all := range []bool{false, true} {
			board := append([]string(nil), c.board...)
			for i := 0; i < c.lands; i++ {
				board = append(board, "Swamp")
			}
			cfg := PlayConfig()
			if all {
				cfg = PlayAllConfig()
			}
			cfg.NoElide = true
			sc, _ := offerScen(t, cfg, board, []string{c.card}, nil)
			var d Decision
			a, ok := offeredAction(sc.s, &d, func(a Action) bool { return a.Kind() == AkMayFlash })
			if ok != (c.want > 0) {
				t.Errorf("%s, every play %v: emerge offered %v", c.name, all, ok)
				continue
			}
			if !ok {
				continue
			}
			sc.s.Apply(a)
			sc.s.StepInto(&d)
			n := 1 // a lone sacrifice may be taken without asking
			if d.Sub == ChCostSacrifice {
				n = int(d.N)
				sc.s.Apply(d.Options[0])
				sc.s.StepInto(&d)
			}
			tapped := 0
			for m := sc.s.ctrlM[0]; m.any(); m = m.rest() {
				if sc.s.perms[m.first()].flags&pfTapped != 0 {
					tapped++
				}
			}
			t.Logf("%s, every play %v: %d sacrifices, %d tapped, %d on the stack", c.name, all, n, tapped, sc.s.sp)
			if all && n != c.want && !DebugSolver || n < c.want && all || n > c.want && !(DebugSolver && all) || tapped != c.tapped || sc.s.sp != 1 {
				t.Errorf("%s, every play %v: %d sacrifices (want %d), %d tapped (want %d), %d on the stack",
					c.name, all, n, c.want, tapped, c.tapped, sc.s.sp)
			}
		}
	}
}

// TestEmergeSacPaysOncePips: the same when the cost asks how a pip is paid, which
// the payment window settles instead of the planner: K'rrik's life for {B}, and
// Cindering Cutthroat's {B/R} under Herigast.
func TestEmergeSacPaysOncePips(t *testing.T) {
	const krrik, herigast = "K'rrik, Son of Yawgmoth", "Herigast, Erupting Nullkite"
	for _, c := range []struct {
		name         string
		board        []string
		land         string
		lands        int
		card, sac    string
		tapped, life int
	}{
		{"five Forests", []string{krrik, offerTreasure}, "Forest", 5, "Crabomination", offerTreasure, 5, 16},
		{"seven Swamps", []string{krrik, offerTreasure}, "Swamp", 7, "Crabomination", offerTreasure, 7, 20},
		{"hybrid", []string{herigast, offerSpawn}, "Swamp", 3, "Cindering Cutthroat", offerSpawn, 3, 20},
		// the sacrificed Spawn taps first (Path's ability): {B} from it, {B} from
		// Herigast and {1} from the Forest, so no life is paid (CR 601.2g, 601.2h)
		{"Spawn that taps for a {B}", []string{krrik, herigast, "Path of Annihilation", offerSpawn}, "Forest", 1, "Vampire Nighthawk", offerSpawn, 2, 20},
	} {
		for _, all := range []bool{false, true} {
			if c.sac == offerSpawn && !all {
				continue // gorge's planned payment leaves Herigast alone to sacrifice
			}
			cfg := PlayConfig()
			if all {
				cfg = PlayAllConfig()
			}
			cfg.NoElide = true
			board := append([]string(nil), c.board...)
			for i := 0; i < c.lands; i++ {
				board = append(board, c.land)
			}
			sc, id := offerScen(t, cfg, board, []string{c.card}, nil)
			s := sc.s
			var d Decision
			a, ok := offeredAction(s, &d, func(a Action) bool { return a.Kind() == AkMayFlash })
			if !ok {
				t.Errorf("%s: not offered", c.name)
				continue
			}
			for i := 0; i < 8; i++ {
				s.Apply(a)
				s.StepInto(&d)
				if d.Kind == DkPriority {
					break
				}
				a = d.Options[0] // a pip: mana before life
				for _, o := range d.Options[:d.N] {
					if d.Sub == ChCostSacrifice && s.objs[Obj(o.Source())].card == id[c.sac] {
						a = o
					}
				}
			}
			tapped := 0
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				if s.perms[m.first()].flags&pfTapped != 0 {
					tapped++
				}
			}
			if tapped != c.tapped || int(s.pl[0].life) != c.life || s.sp == 0 {
				t.Errorf("%s, every play %v: %d tapped, %d life, %d on the stack; want %d tapped, %d life",
					c.name, all, tapped, s.pl[0].life, s.sp, c.tapped, c.life)
			}
		}
	}
}

// TestOfferAllTaxedEnergyCast: Primal Prayers' cast for {E} costs {3} more for a
// card Disruptor Flute names (CR 601.2f, 118.9d), and the untapped lands may pay
// that: three do, two do not, and without energy the cast is not there.
func TestOfferAllTaxedEnergyCast(t *testing.T) {
	const card = "Tamiyo, Inquisitive Student"
	for _, c := range []struct {
		lands, energy int
		want          bool
	}{{3, 1, true}, {2, 1, false}, {3, 0, false}} {
		board := []string{"Primal Prayers", "Disruptor Flute"}
		for i := 0; i < c.lands; i++ {
			board = append(board, "Forest")
		}
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, board, []string{card}, nil)
		s := sc.s
		var d Decision
		s.StepInto(&d) // the Flute asks for its name
		for _, a := range d.Options[:d.N] {
			if d.Sub == ChGenName && CardID(a.Mode()) == id[card] {
				s.Apply(a)
				break
			}
		}
		s.g.energy[0] = uint8(c.energy)
		a, ok := offeredAction(s, &d, func(a Action) bool { return a.Kind() == AkCast && FeatIsZeroAltTgt(uint8(a.Target())) })
		if ok != c.want {
			t.Errorf("%d Forests, %d energy: offered %v, want %v", c.lands, c.energy, ok, c.want)
			continue
		}
		if !ok {
			continue
		}
		undos := s.undos
		s.Apply(a)
		s.StepInto(&d)
		if s.undos != undos || s.sp != 1 || s.g.energy[0] != 0 {
			t.Errorf("the cast was taken back %v, %d on the stack, %d energy left", s.undos != undos, s.sp, s.g.energy[0])
		}
	}
}

// TestEmergeBesideItsOwnSacrifice: Arbiter of Woe ({4}{B}{B}, "sacrifice a creature") cast for emerge with Herigast (mana value 9)
// owes {B}{B} and one creature more, which may tap for mana before it is sacrificed (CR 601.2g, 601.2h) but not be sacrificed twice.
func TestEmergeBesideItsOwnSacrifice(t *testing.T) {
	const herigast, arbiter = "Herigast, Erupting Nullkite", "Arbiter of Woe"
	for _, tc := range []struct {
		board []string
		want  bool
	}{
		{[]string{herigast, "Swamp", "Swamp"}, false},
		{[]string{herigast, "Swamp", "Swamp", offerSpawn}, true},
		{[]string{herigast, "Swamp", offerSpawn, "Path of Annihilation"}, true},
		{[]string{herigast, "Swamp", offerSpawn}, false},
		{[]string{herigast, "Swamp", offerTreasure, offerSpawn}, true},
	} {
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, _ := offerScen(t, cfg, tc.board, []string{arbiter}, nil)
		s := sc.s
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		var d Decision
		a, ok := offeredAction(s, &d, func(a Action) bool { return a.Kind() == AkMayFlash })
		if ok != tc.want {
			t.Errorf("%v: emerge offered %v", tc.board, ok)
		}
		if !ok {
			continue
		}
		for s.Apply(a); ; s.Apply(d.Options[0]) {
			if s.StepInto(&d); d.Kind == DkPriority || d.Kind == DkNone {
				break
			}
		}
		if s.sp != 1 {
			t.Errorf("%v: %d on the stack after the emerge cast", tc.board, s.sp)
		}
	}
}
