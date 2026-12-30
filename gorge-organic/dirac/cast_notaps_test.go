package dirac

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestCastWithNothingTapped: improvise and convoke are a choice (CR 702.51a, 702.126a), so what casts a spell without them casts it
// with them: here the Eldrazi Spawn that Skittering Precursor makes when Phyrexian Tower sacrifices another creature.
func TestCastWithNothingTapped(t *testing.T) {
	const tower, precursor, archway = "Phyrexian Tower", "Skittering Precursor", "Archway of Innovation"
	for _, c := range []struct {
		spell string
		board []string
		want  bool
	}{
		// {3}{U}{U}: the Treasures, {B}{B} and the Spawn.
		{"Depth Defiler", []string{"Savannah Lions", offerTreasure, precursor, tower, offerTreasure}, true},
		{"Depth Defiler", []string{"Savannah Lions", offerTreasure, tower, offerTreasure}, false},
		// {4}{B/P}{B/P}{B/P}: the Treasures, {B}{B} and 6 life.
		{"K'rrik, Son of Yawgmoth", []string{"Savannah Lions", offerTreasure, tower, offerTreasure}, true},
		{"K'rrik, Son of Yawgmoth", []string{"Savannah Lions", offerTreasure, tower}, false},
	} {
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, append([]string{"Island", archway}, c.board...), []string{c.spell}, nil)
		s := sc.s
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		if a, ok := playAt(s, id[archway], AkActivate); !ok || !finishPlay(s, a) {
			t.Fatalf("%v: precondition: Archway of Innovation was not activated", c.board)
		}
		offered, rnd := false, uint32(1)
		var d Decision
		offeredAction(s, &d, func(a Action) bool { return a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id[c.spell] })
		for _, a := range d.Options[:d.N] {
			if a.Kind() != AkCast || s.objs[Obj(a.Source())].card != id[c.spell] {
				continue
			}
			offered = true
			for range 20 {
				w := randomFinish(s, a, &rnd)
				if w.undos != s.undos || w.sp == 0 {
					t.Errorf("%s, %v: a payment picked at random was taken back", c.spell, c.board)
					break
				}
				if w.offerM != s.offerM {
					t.Fatalf("%s, %v: the next spell is still kept from its taps", c.spell, c.board)
				}
			}
		}
		if offered != c.want {
			t.Errorf("%s, %v: offered %v, want %v", c.spell, c.board, offered, c.want)
		}
	}
}

// TestTowerBeforeAConvokedCast: Overrun ({2}{G}{G}{G}, mana of any type) from exile under Party Thrasher. The Tower sacrifices the
// Lions first, Skittering Precursor makes an Eldrazi Spawn, and then {B}{B}, the three creatures' taps and the floating mana pay
// it (CR 605.3a, 702.51a). So the cast is on the menu, sacrifice and trigger in it (mana_sacself.go). Without that the Tower's own
// ability is, and after it and its trigger the cast.
func TestTowerBeforeAConvokedCast(t *testing.T) {
	const thrasher, tower, precursor = "Party Thrasher", "Phyrexian Tower", "Skittering Precursor"
	for _, c := range []struct {
		board []string
		want  bool
	}{
		{[]string{thrasher, tower, precursor, "Savannah Lions"}, true},
		{[]string{thrasher, tower, "Llanowar Elves", "Savannah Lions"}, false}, // no Spawn: four mana
		{[]string{tower, precursor, "Savannah Lions"}, false},                  // no convoke
	} {
		s, o, id := exiledScen(t, "Overrun", 0, kop.MayPlayAnyType, c.board)
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		if a, ok := playAt(s, s.objs[o].card, AkCast); c.want && !ok {
			t.Errorf("%v: Overrun is not offered", c.board)
		} else if rnd := coverRNG(3); ok && !stDone(s, a, rnd.n) {
			t.Errorf("%v: Overrun was taken back", c.board)
		}
		if DebugSolver {
			continue // it pays with the Tower inside the cast whatever the switch says
		}
		DebugNoSacSelf = true
		defer func() { DebugNoSacSelf = false }()
		if a, ok := playAt(s, id[tower], AkActivate); ok != c.want {
			t.Errorf("%v: the Tower's own ability offered %v, want %v", c.board, ok, c.want)
		} else if ok {
			s.Apply(a)
			var d Decision
			cast := false
			for range 12 { // the creature, then both players pass for the trigger
				s.StepInto(&d)
				if cast = d.Kind == DkPriority && slices.ContainsFunc(d.Options[:d.N], func(x Action) bool { return x.Kind() == AkCast && Obj(x.Source()) == o }); cast {
					break
				}
				s.Apply(d.Options[d.N-1])
			}
			if !cast {
				t.Errorf("%v: Overrun is not offered after the Tower and its trigger", c.board)
			}
		}
	}
}

// TestOtherCastsWithNothingTapped: the same for a kicked cast and a flashback one. The creature sacrificed to the Tower is asked for
// before the flashback spell is announced, and improvise stays out of it until the play is over.
func TestOtherCastsWithNothingTapped(t *testing.T) {
	const tower, precursor, archway = "Phyrexian Tower", "Skittering Precursor", "Archway of Innovation"
	for _, c := range []struct {
		hand, grave string
		mode        uint8
		board       []string
	}{
		// {1}{G} and {2}{G}: the Forest, the Elves, {B}{B} and the Eldrazi Spawn.
		{hand: "Gnarlid Colony", mode: 1, board: []string{precursor, "Llanowar Elves", "Forest", tower}},
		{hand: "Arbiter of Woe", grave: "Eviscerator's Insight", mode: 2, board: []string{"Worn Powerstone", tower, precursor, "Savannah Lions"}},
		{hand: "Arbiter of Woe", grave: "Bulk Up", mode: 2, board: []string{offerTreasure, "Herigast, Erupting Nullkite", offerTreasure, tower, precursor, "Llanowar Elves"}},
	} {
		cfg := PlayAllConfig()
		cfg.NoElide = true
		var grave []string
		spell := c.hand
		if c.grave != "" {
			grave, spell = []string{c.grave}, c.grave
		}
		sc, id := offerScen(t, cfg, append([]string{"Island", archway}, c.board...), []string{c.hand}, grave)
		s := sc.s
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		if a, ok := playAt(s, id[archway], AkActivate); !ok || !finishPlay(s, a) {
			t.Fatalf("%v: precondition: Archway of Innovation was not activated", c.board)
		}
		offered, rnd := false, uint32(1)
		var d Decision
		offeredAction(s, &d, func(a Action) bool {
			return a.Kind() == AkCast && a.Mode() == c.mode && s.objs[Obj(a.Source())].card == id[spell]
		})
		for _, a := range d.Options[:d.N] {
			if a.Kind() != AkCast || a.Mode() != c.mode || s.objs[Obj(a.Source())].card != id[spell] {
				continue
			}
			offered = true
			for range 20 {
				if w := randomFinish(s, a, &rnd); w.undos != s.undos || w.sp == 0 || w.offerM != s.offerM {
					t.Errorf("%s, %v: a payment picked at random was taken back, or the next spell is still kept from its taps", spell, c.board)
					break
				}
			}
		}
		if !offered {
			t.Errorf("%s, mode %d, %v: not offered", spell, c.mode, c.board)
		}
	}
}

// TestHybridSparesTreasures: {2}{U/B}{U/B} (Mind Drill Assailant) beside lands that pay it sacrifices nothing, whichever colours are
// chosen (CR 601.2g).
func TestHybridSparesTreasures(t *testing.T) {
	cfg := PlayAllConfig()
	cfg.NoElide = true
	const archway, spell = "Archway of Innovation", "Mind Drill Assailant"
	sc, id := offerScen(t, cfg, []string{"Island", archway, offerTreasure, offerTreasure, offerSpawn, "Island", "Island", "Swamp", "Swamp", "Mountain", "Plains"}, []string{spell}, nil)
	s := sc.s
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		s.perms[m.first()].flags &^= pfTapped | pfSick
	}
	if a, ok := playAt(s, id[archway], AkActivate); !ok || !finishPlay(s, a) {
		t.Fatal("precondition: Archway of Innovation was not activated")
	}
	a, ok := playAt(s, id[spell], AkCast)
	if !ok {
		t.Fatal("precondition: not offered")
	}
	rnd := uint32(1)
	for range 40 {
		if w := randomFinish(s, a, &rnd); w.fieldM(0).count() != s.fieldM(0).count() {
			t.Fatal("a token was sacrificed although lands pay the spell")
		}
	}
}
