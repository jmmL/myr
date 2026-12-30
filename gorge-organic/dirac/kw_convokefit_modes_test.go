package dirac

import (
	"slices"
	"testing"
)

// TestImproviseKeepsAColourSource: improvise is optional (CR 702.126a), so whichever way a card is cast, Solar Transformer may stay
// untapped for the coloured mana it makes for an energy. Archway of Innovation gives the improvise. The first case is the final MH3
// check's (part 5, odd decks, game 1249): Frogmyr Enforcer prototyped for {2}{R} beside six untapped Islands. Without energy, or with
// one land fewer, nothing pays the colour or the total.
func TestImproviseKeepsAColourSource(t *testing.T) {
	defer func() { DebugNoFaceTapFit, DebugNoAltTapFit, DebugNoTapFitEnergy = false, false, false }()
	const archway = "Archway of Innovation"
	for _, tc := range []struct {
		name, card, land string
		lands            int // untapped once Archway's ability is paid for
		grave            bool
		tgt, mode        uint8
		least            int // the fewest such lands that pay
		more             []string
	}{
		{"prototyped, as in the game", "Frogmyr Enforcer", "Island", 6, false, 1, castFace, 2, nil},
		{"prototyped", "Frogmyr Enforcer", "Island", 2, false, 1, castFace, 2, nil},
		{"evoked", "Nulldrifter", "Plains", 2, false, castEvokeTgt, 0, 2, nil},
		{"flashback", "Deep Analysis", "Plains", 1, true, 0, 2, 1, nil},
		{"flashback, another colour", "Eviscerator's Insight", "Plains", 4, true, 0, 2, 4, nil},
		{"kicked", "Goblin Bushwhacker", "Mountain", 1, false, 0, 1, 1, nil},
		{"kicked instant", "Orim's Chant", "Plains", 1, false, 0, 1, 1, nil},
		{"retraced", "Accursed Marauder", "Plains", 1, true, retraceTgt, 2, 1, []string{"Six"}},
		{"an ordinary cast beside Path of Annihilation", "Ajani, Caller of the Pride", "Island", 1, false, 0, 0, 0, []string{offerSpawn, "Path of Annihilation"}},
	} {
		for _, v := range []struct {
			name   string
			energy uint8
			fewer  bool
			off    bool
			want   bool
		}{
			{"", 1, false, false, true},
			{", no energy", 0, false, false, false},
			{", a land short", 1, true, false, false},
			{", switched off", 1, false, true, false},
		} {
			if v.fewer && tc.least == 0 {
				continue // (Path of Annihilation taps for the {1})
			}
			t.Run(tc.name+v.name, func(t *testing.T) {
				if notSolver(PlayAllConfig(), v.off) {
					t.Skip()
				}
				DebugNoFaceTapFit, DebugNoAltTapFit, DebugNoTapFitEnergy = v.off, v.off, v.off
				n := tc.lands
				if v.fewer {
					n = tc.least - 1
				}
				board := append([]string{archway, "Island", "Solar Transformer"}, slices.Repeat([]string{tc.land}, n)...)
				board = append(board, tc.more...)
				hand, grave := []string{tc.card}, []string(nil)
				if tc.grave {
					hand, grave = []string{"Forest"}, hand // (the land that retrace discards)
				}
				cfg := PlayAllConfig()
				cfg.NoElide = true
				sc, id := offerScen(t, cfg, board, hand, grave)
				s := sc.s
				readySources(s)
				s.g.energy[0] = v.energy
				s.BotMenu()
				a, ok := playAt(s, id[archway], AkActivate)
				if !ok {
					t.Fatal("precondition: Archway of Innovation can't be activated")
				}
				s.Apply(a)
				var d Decision
				for s.StepInto(&d); s.sp != 0; s.StepInto(&d) {
					s.Apply(d.Options[0])
				}
				i := slices.IndexFunc(d.Options[:d.N], func(a Action) bool {
					return a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id[tc.card] && uint8(a.Target()) == tc.tgt && a.Mode() == tc.mode // code-ok: a mark, no object
				})
				if (i >= 0) != v.want {
					t.Fatalf("offered: %v, want %v (%v)", i >= 0, v.want, d.Options[:d.N])
				}
				if i >= 0 && !finishPlay(s, d.Options[i]) {
					t.Fatal("the cast was taken back")
				}
				if i >= 0 && s.g.energy[0] != 0 {
					t.Errorf("%d energy left: the colour came from nowhere", s.g.energy[0])
				}
			})
		}
	}
}

// TestEnergyPaymentKeepsRestrictions: Clement, the Worrywort's Frogs make mana for creature spells only (CR 106.6), so with improvise
// Island, Llanowar Elves and Solar Transformer's {R} are three mana for Hidetsugu's Second Rite, which costs four.
func TestEnergyPaymentKeepsRestrictions(t *testing.T) {
	const archway, rite = "Archway of Innovation", "Hidetsugu's Second Rite"
	cfg := PlayAllConfig()
	cfg.NoElide = true
	sc, id := offerScen(t, cfg, []string{archway, "Island", "Solar Transformer", "Clement, the Worrywort", "Llanowar Elves", "Island"}, []string{rite}, nil)
	s := sc.s
	readySources(s)
	s.g.energy[0] = 1
	s.BotMenu()
	a, ok := playAt(s, id[archway], AkActivate) // (it taps one Island)
	if !ok {
		t.Fatal("precondition: Archway of Innovation can't be activated")
	}
	s.Apply(a)
	var d Decision
	for s.StepInto(&d); s.sp != 0; s.StepInto(&d) {
		s.Apply(d.Options[0])
	}
	if _, ok = playAt(s, id[rite], AkCast); ok {
		t.Error("offered with three mana it may spend")
	}
}

// TestSpawnTapsThenPays: beside Path of Annihilation an Eldrazi Spawn taps for a colour and can still be sacrificed, for {C} or for
// the spell's own cost (CR 601.2g, 601.2h), with Archway of Innovation's improvise as without it. No energy: Solar Transformer makes {C}.
func TestSpawnTapsThenPays(t *testing.T) {
	defer func() { DebugPlanTakesOwed, DebugKickGuardsDecide = false, false }()
	const archway = "Archway of Innovation"
	for _, tc := range []struct {
		name, card, land string
		lands            int
		mode             uint8
		off              *bool
		want             bool
	}{
		{"the Spawn is Arbiter's creature", "Arbiter of Woe", "Swamp", 4, 0, nil, true},
		{"mutation: the plan sacrifices it", "Arbiter of Woe", "Swamp", 4, 0, &DebugPlanTakesOwed, false},
		{"a Swamp short", "Arbiter of Woe", "Swamp", 3, 0, nil, false},
		{"the Spawn is Expel's target and makes two mana", "Expel the Unworthy", "Plains", 2, 1, nil, true},
		{"mutation: the guards alone", "Expel the Unworthy", "Plains", 2, 1, &DebugKickGuardsDecide, false},
		{"a Plains short", "Expel the Unworthy", "Plains", 1, 1, nil, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if DebugSolver && tc.off != nil {
				t.Skip("a switch of the payment the solver replaces")
			}
			if tc.off != nil {
				*tc.off = true
				defer func() { *tc.off = false }()
			}
			cfg := PlayAllConfig()
			cfg.NoElide = true
			board := append([]string{archway, "Island", "Solar Transformer", offerSpawn, "Path of Annihilation"}, slices.Repeat([]string{tc.land}, tc.lands)...)
			sc, id := offerScen(t, cfg, board, []string{tc.card}, nil)
			s := sc.s
			readySources(s)
			s.BotMenu()
			a, ok := playAt(s, id[archway], AkActivate)
			if !ok {
				t.Fatal("precondition: Archway of Innovation can't be activated")
			}
			s.Apply(a)
			var d Decision
			for s.StepInto(&d); s.sp != 0; s.StepInto(&d) {
				s.Apply(d.Options[0])
			}
			i := slices.IndexFunc(d.Options[:d.N], func(a Action) bool {
				return a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id[tc.card] && a.Mode() == tc.mode
			})
			if (i >= 0) != tc.want {
				t.Fatalf("offered: %v, want %v", i >= 0, tc.want)
			}
			if i < 0 {
				return
			}
			cast := d.Options[i]
			if !finishPlay(s.fork(), cast) {
				t.Error("the cast was taken back")
			}
			s.unfork()
			if tc.mode == 1 { // the only creature is the target, chosen before it is sacrificed (CR 601.2c, 601.2g)
				s.Apply(cast)
				for s.StepInto(&d); d.Kind == DkChoose; s.StepInto(&d) {
					s.Apply(d.Options[0])
				}
				if d.Kind != DkTarget {
					t.Errorf("Expel the Unworthy's target was not asked: decision kind %d", d.Kind)
				}
			}
		})
	}
}

// TestOnlyTargetPays: the one creature Expel the Unworthy can target is chosen, and may then make the mana for it, tapped through
// Path of Annihilation or sacrificed (CR 601.2c, 601.2g). It exiles nothing then, and is legal to cast all the same.
func TestOnlyTargetPays(t *testing.T) {
	defer func() { DebugKickGuardsDecide, DebugPlainTargetKept = false, false }()
	const archway, expel, solar, path = "Archway of Innovation", "Expel the Unworthy", "Solar Transformer", "Path of Annihilation"
	for _, tc := range []struct {
		name  string
		board []string
		mode  uint8
		off   *bool
		want  bool
	}{
		{"kicked, five taps", []string{offerSpawn, solar, "Plains", path, "Swamp", "Plains"}, 1, nil, true},
		{"mutation: kicked, five taps", []string{offerSpawn, solar, "Plains", path, "Swamp", "Plains"}, 1, &DebugKickGuardsDecide, false},
		{"kicked, the Spawn sacrificed", []string{offerSpawn, solar, solar, "Plains", "Plains"}, 1, nil, true},
		{"kicked, one mana short", []string{offerSpawn, solar, "Plains", "Plains"}, 1, nil, false},
		{"the Spawn alone", []string{offerSpawn, path}, 0, nil, true},
		{"mutation: the Spawn alone", []string{offerSpawn, path}, 0, &DebugPlainTargetKept, false},
		{"the Spawn alone beside improvise", []string{archway, "Island", offerSpawn, path}, 0, nil, true},
		{"an Eldrazi only the kicked cast can target", []string{offerSpawn, path, "Herigast, Erupting Nullkite"}, 0, nil, true},
		{"no white mana", []string{offerSpawn, solar}, 0, nil, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if DebugSolver && tc.off != nil {
				t.Skip("a switch of the payment the solver replaces")
			}
			if tc.off != nil {
				*tc.off = true
				defer func() { *tc.off = false }()
			}
			cfg := PlayAllConfig()
			cfg.NoElide = true
			sc, id := offerScen(t, cfg, tc.board, []string{expel}, nil)
			s := sc.s
			readySources(s)
			if len(tc.board) == 3 && tc.board[2] != solar { // the Spawn came this turn: Herigast taps, the Spawn is only sacrificed
				sick := s.ctrlM[0].first()
				s.perms[sick].flags |= pfSick
				s.touchSl(sick)
			}
			s.BotMenu()
			var d Decision
			if a, ok := playAt(s, id[archway], AkActivate); ok && tc.board[0] == archway {
				s.Apply(a)
			}
			for s.StepInto(&d); s.sp != 0; s.StepInto(&d) {
				s.Apply(d.Options[0])
			}
			i := slices.IndexFunc(d.Options[:d.N], func(a Action) bool {
				return a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id[expel] && a.Mode() == tc.mode
			})
			if (i >= 0) != tc.want {
				t.Fatalf("offered: %v, want %v", i >= 0, tc.want)
			}
			if i < 0 {
				return
			}
			cast := d.Options[i]
			if !finishPlay(s.fork(), cast) {
				t.Error("the cast was taken back")
			}
			s.unfork()
			s.Apply(cast)
			for s.StepInto(&d); d.Kind == DkChoose; s.StepInto(&d) {
				s.Apply(d.Options[0])
			}
			if d.Kind != DkTarget {
				t.Errorf("the target was not asked: decision kind %d", d.Kind)
			}
		})
	}
}

// TestEnergyPaysOneColour: a cast that needs one coloured mana from Solar Transformer's energy and one from a Treasure is offered and
// paid, kicked and overloaded (CR 601.2g, 605.3a), where the plain cast has no target (Serra Angel's mana value is 5). A restricted mana ability that only some card in the game grants changes nothing.
func TestEnergyPaysOneColour(t *testing.T) {
	defer func() { DebugNoEnergyOffer = false }()
	const solar, stone, treasure, clement = "Solar Transformer", "Worn Powerstone", "c_a_treasure_sac", "Clement, the Worrywort"
	const angel = "Serra Angel"
	for _, tc := range []struct {
		name, card string
		board      []string
		mode       uint8
		energy     int
		hand       []string
		off, want  bool
	}{
		{"kicked", "Expel the Unworthy", []string{angel, solar, stone, stone, treasure}, 1, 1, nil, false, true},
		{"kicked with a Swamp", "Expel the Unworthy", []string{angel, solar, stone, "Swamp", treasure}, 1, 1, nil, false, true},
		{"mutation: kicked", "Expel the Unworthy", []string{angel, solar, stone, stone, treasure}, 1, 1, nil, true, false},
		{"kicked, no energy", "Expel the Unworthy", []string{angel, solar, stone, stone, treasure}, 1, 0, nil, false, false},
		{"kicked, a mana short", "Expel the Unworthy", []string{angel, solar, stone, treasure}, 1, 1, nil, false, false},
		{"Clement in hand", "Expel the Unworthy", []string{angel, solar, stone, stone, treasure}, 1, 1, []string{clement}, false, true},
		{"overloaded", "Fangs of Kalonia", []string{solar, stone, stone, treasure}, 0, 1, nil, false, true},
		{"mutation: overloaded", "Fangs of Kalonia", []string{solar, stone, stone, treasure}, 0, 1, nil, true, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if DebugSolver && tc.off {
				t.Skip("a switch of the payment the solver replaces")
			}
			DebugNoEnergyOffer = tc.off
			cfg := PlayAllConfig()
			cfg.NoElide = true
			sc, id := offerScen(t, cfg, tc.board, append([]string{tc.card}, tc.hand...), nil)
			s := sc.s
			readySources(s)
			s.g.energy[0] = uint8(tc.energy)
			s.BotMenu()
			var d Decision
			s.StepInto(&d)
			i := slices.IndexFunc(d.Options[:d.N], func(a Action) bool {
				return a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id[tc.card] && a.Mode() == tc.mode && (tc.mode == 1 || a.Target() == castOverloadTgt)
			})
			if (i >= 0) != tc.want {
				t.Fatalf("offered: %v, want %v", i >= 0, tc.want)
			}
			if i >= 0 && !finishPlay(s, d.Options[i]) {
				t.Error("the cast was taken back")
			}
			if i >= 0 && s.g.energy[0] != 0 {
				t.Errorf("%d energy left, want 0", s.g.energy[0])
			}
		})
	}
}

// TestOnlyTargetOfAnAuraPays: an Aura whose one possible target is the Eldrazi Spawn that must pay for it is cast on it and not taken
// back (CR 601.2c, 601.2g).
func TestOnlyTargetOfAnAuraPays(t *testing.T) {
	defer func() { DebugPlainTapsFirst = false }()
	for _, tc := range []struct {
		card   string
		board  []string
		energy uint8
	}{
		{"Imprisoned in the Moon", []string{offerSpawn, "Path of Annihilation", "Solar Transformer"}, 0},
		{"Imprisoned in the Moon", []string{offerSpawn, "Path of Annihilation", "Solar Transformer"}, 1},
		{"Glasswing Grace", []string{offerSpawn, "Island", "Plains", "Solar Transformer", "c_a_treasure_sac"}, 1},
	} {
		for _, tapsFirst := range []bool{false, true} {
			if DebugSolver && tapsFirst {
				continue // a switch of the payment the solver replaces
			}
			DebugPlainTapsFirst = tapsFirst
			cfg := PlayAllConfig()
			cfg.NoElide = true
			sc, id := offerScen(t, cfg, tc.board, []string{tc.card}, nil)
			s := sc.s
			readySources(s)
			s.g.energy[0] = tc.energy
			s.BotMenu()
			a, ok := playAt(s, id[tc.card], AkCast)
			if done := ok && finishPlay(s, a); done == tapsFirst {
				t.Errorf("%s, %d energy, mana first %v: offered %v, cast %v", tc.card, tc.energy, tapsFirst, ok, done)
			}
		}
	}
}
