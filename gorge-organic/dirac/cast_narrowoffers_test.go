package dirac

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// finishPlay applies a and answers every question with its first option until
// the stack is empty again; false if the engine took the play back.
func finishPlay(s *State, a Action) bool {
	var d Decision
	undos := s.undos
	for s.Apply(a); ; s.Apply(a) {
		s.StepInto(&d)
		if d.Kind == DkNone || d.Kind == DkPriority && s.sp == 0 {
			return s.undos == undos
		}
		a = sparing(s, &d)
		if d.Kind == DkPriority {
			a = MakeAction(AkPass, 0, 0, 0)
		}
	}
}

// sparing is the first option of d, or of a question which permanent pays for a play (mana_solverask.go), the first that is not the play's target.
func sparing(s *State, d *Decision) Action {
	if d.Kind == DkChoose && d.Sub == ChCostSacrifice && s.buildLive() {
		e := &s.bld().e
		for _, a := range d.Options[:d.N] {
			if a.Kind() == AkChoose && !slices.Contains(e.tgt[:e.nt], TCode(Obj(a.Source()))) {
				return a
			}
		}
	}
	return d.Options[0]
}

// TestNarrowMenuOffersFromSources: escape, retrace and an ability a static
// grants are legal from untapped lands (CR 702.138a, 702.81a, 602.2), so the
// menu of a seat without Config.OfferAll lists them too where bots and people
// play.
func TestNarrowMenuOffersFromSources(t *testing.T) {
	m := []string{"Mountain", "Mountain", "Mountain", "Mountain", "Mountain", "Mountain"}
	f := []string{"Forest", "Forest", "Forest", "Forest", "Forest", "Forest"}
	bolts := func(n int, last string) []string {
		g := []string{last}
		for i := 0; i < n; i++ {
			g = append(g, "Goldvein Pick")
		}
		return g
	}
	seven := bolts(7, "Forest")
	for _, tc := range []struct {
		name               string
		board, hand, grave []string
		card               string
		kind               ActionKind
		want               bool
	}{
		{"Fledgling Dragon, threshold", append([]string{"Fledgling Dragon"}, m[:1]...), nil, seven, "Fledgling Dragon", AkActivate, true},
		{"Fledgling Dragon, six cards", append([]string{"Fledgling Dragon"}, m[:1]...), nil, seven[:6], "Fledgling Dragon", AkActivate, false},
		{"Fledgling Dragon, no red", append([]string{"Fledgling Dragon"}, f[:1]...), nil, seven, "Fledgling Dragon", AkActivate, false},
		{"Nethergoyf escape", []string{"Swamp", "Swamp", "Swamp"}, nil, []string{"Nethergoyf", "Savannah Lions", "Forest", "Burst Lightning", "Goldvein Pick"}, "Nethergoyf", AkCast, true},
		{"Nethergoyf, one Swamp", []string{"Swamp"}, nil, []string{"Nethergoyf", "Savannah Lions", "Forest", "Burst Lightning", "Goldvein Pick"}, "Nethergoyf", AkCast, false},
		{"Phlage escape", []string{"Mountain", "Mountain", "Plains", "Plains"}, nil, append([]string{"Phlage, Titan of Fire's Fury"}, bolts(5, "Forest")...), "Phlage, Titan of Fire's Fury", AkCast, true},
		{"Six's retrace", append([]string{"Six"}, f[:2]...), []string{"Forest"}, []string{"Llanowar Elves"}, "Llanowar Elves", AkCast, true},
		{"retrace with no land to discard", append([]string{"Six"}, f[:2]...), nil, []string{"Llanowar Elves"}, "Llanowar Elves", AkCast, false},
	} {
		for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
			sc, id := offerScen(t, cfg, tc.board, tc.hand, tc.grave)
			s := sc.s
			a, got := playAt(s, id[tc.card], tc.kind)
			if got != tc.want {
				t.Errorf("%s (offerAll %d): offered %v, want %v", tc.name, cfg.OfferAll, got, tc.want)
			}
			if got && tc.want && !finishPlay(s, a) {
				t.Errorf("%s (offerAll %d): the play was taken back", tc.name, cfg.OfferAll)
			}
		}
	}
}

// TestAddedPlaysThatCantBePaidAreOffBothMenus: one permanent counted twice (a
// Three Tree Mascot as mana and as its own filter) pays for nothing, and Luminous
// Rebuke's exiled card is never offered and then taken back.
func TestAddedPlaysThatCantBePaidAreOffBothMenus(t *testing.T) {
	for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
		sc, id := offerScen(t, cfg, []string{"Fledgling Dragon", "Three Tree Mascot", "Clement, the Worrywort"}, nil,
			[]string{"Forest", "Goldvein Pick", "Goldvein Pick", "Goldvein Pick", "Goldvein Pick", "Goldvein Pick", "Goldvein Pick"})
		if a, got := playAt(sc.s, id["Fledgling Dragon"], AkActivate); got && !finishPlay(sc.s, a) {
			t.Errorf("Fledgling Dragon (offerAll %d): offered and taken back", cfg.OfferAll)
		}
		sc, id = offerScen(t, cfg, []string{"Rogue's Passage", "Rogue's Passage", "Rogue's Passage", "Rogue's Passage", "Rogue's Passage", "Savannah Lions"},
			[]string{"Abstruse Appropriation"}, []string{"Luminous Rebuke"})
		s := sc.s
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			if s.cardAt(m.first()) == id["Savannah Lions"] {
				s.perms[m.first()].flags |= pfTapped
			}
		}
		o := sc.obj(id["Luminous Rebuke"], 1)
		s.place(o, kop.ZoneExile, false)
		*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0, turn: mayWord(s.turn) | mayTurnConvC}
		s.g.nmay++
		if a, got := playAt(s, id["Luminous Rebuke"], AkCast); got && !finishPlay(s, a) {
			t.Errorf("Luminous Rebuke (offerAll %d): offered and taken back", cfg.OfferAll)
		}
	}
}

// TestGrantedManaPaysTargetPricedCast: the {C} a creature under Imprisoned in the
// Moon makes pays Luminous Rebuke, at its full {4}{W} and at the {1}{W} a tapped
// target leaves (CR 605.1a, 601.2f), on both menus.
func TestGrantedManaPaysTargetPricedCast(t *testing.T) {
	for _, tc := range []struct {
		name         string
		plains       int
		tapped, want bool
	}{
		{"full price", 4, false, true},
		{"full price, one short", 3, false, false},
		{"tapped target", 1, true, true},
		{"tapped target, one short", 0, true, false},
	} {
		for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
			board := []string{"Eager Trufflesnout", "Savannah Lions"}
			for range tc.plains {
				board = append(board, "Plains")
			}
			sc, id := offerScen(t, cfg, board, []string{"Luminous Rebuke", "Imprisoned in the Moon"}, nil)
			s := sc.s
			moon := sc.perm(id["Imprisoned in the Moon"], 1)
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				switch s.cardAt(m.first()) {
				case id["Eager Trufflesnout"]:
					s.perms[sc.slot(moon)].attached = m.first()
					s.loseAllOnset(sc.k, sc.slot(moon), m.first())
				case id["Savannah Lions"]:
					if tc.tapped {
						s.perms[m.first()].flags |= pfTapped
					}
				}
			}
			s.Step()
			a, got := playAt(s, id["Luminous Rebuke"], AkCast)
			if got != tc.want {
				t.Errorf("%s (offerAll %d): offered %v, want %v", tc.name, cfg.OfferAll, got, tc.want)
			}
			if got && !finishPlay(s, a) {
				t.Errorf("%s (offerAll %d): the play was taken back", tc.name, cfg.OfferAll)
			}
		}
	}
}

// TestGrantedManaPaysExtraCostCasts: the mana Path of Annihilation's ability gives
// Eldrazi pays an escalate or a replicate card as it pays any other (CR 605.1a,
// 601.2g), on both menus.
func TestGrantedManaPaysExtraCostCasts(t *testing.T) {
	const eldrazi = "It That Heralds the End"
	set := cardsettest.Synth(t, "std-mh3")
	for _, tc := range []struct {
		card  string
		board []string
		want  bool
	}{
		{"Collective Resistance", []string{"Forest", eldrazi}, true},
		{"Collective Resistance", []string{eldrazi, eldrazi}, true},
		{"Collective Resistance", []string{eldrazi}, false},
		{"Reiterating Bolt", []string{"Mountain", eldrazi}, true},
		{"Reiterating Bolt", []string{"Forest", eldrazi}, true},
		{"Reiterating Bolt", []string{"Mountain"}, false},
	} {
		for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
			sc, id := offerScenIn(t, set, cfg, append([]string{"Path of Annihilation"}, tc.board...), []string{tc.card, "Vexing Bauble", eldrazi}, nil)
			s := sc.s
			sc.perm(id["Vexing Bauble"], 1) // a target for the one,
			sc.perm(id[eldrazi], 1)         // and for the other
			a, got := playAt(s, id[tc.card], AkCast)
			if got != tc.want {
				t.Errorf("%s from %v (offerAll %d): offered %v, want %v", tc.card, tc.board, cfg.OfferAll, got, tc.want)
			}
			if got && !finishPlay(s, a) {
				t.Errorf("%s from %v (offerAll %d): the play was taken back", tc.card, tc.board, cfg.OfferAll)
			}
		}
	}
}

// TestGrantedPairPaysTargetPricedCast: New Horizons lets a Plains make {G}{G} or {W}{W}, two mana where the planner counts one
// ability a source (CR 601.2g). Luminous Rebuke costs {1}{W} at the tapped Lions and {4}{W} at the untapped ones.
func TestGrantedPairPaysTargetPricedCast(t *testing.T) {
	set := cardsettest.Synth(t, "std-fdn")
	for _, tc := range []struct {
		lands  []string
		tapped bool
		want   bool
	}{
		{[]string{"Plains"}, true, true},
		{[]string{"Forest"}, true, true},
		{[]string{"Plains"}, false, false},
		{[]string{"Plains", "Plains", "Plains", "Plains"}, false, true},
		{[]string{"Plains", "Plains", "Plains"}, false, false},
	} {
		for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
			sc, id := offerScenIn(t, set, cfg, append([]string{"New Horizons"}, tc.lands...), []string{"Luminous Rebuke", "Savannah Lions"}, nil)
			s := sc.s
			if lions := sc.perm(id["Savannah Lions"], 1); tc.tapped {
				s.perms[sc.slot(lions)].flags |= pfTapped
			}
			enchantALand(s, id["New Horizons"])
			a, got := playAt(s, id["Luminous Rebuke"], AkCast)
			if got != tc.want {
				t.Errorf("%v, tapped %v (offerAll %d): offered %v, want %v", tc.lands, tc.tapped, cfg.OfferAll, got, tc.want)
			}
			if got && !finishPlay(s, a) {
				t.Errorf("%v, tapped %v (offerAll %d): the play was taken back", tc.lands, tc.tapped, cfg.OfferAll)
			}
		}
	}
}

// enchantALand attaches player 0's Aura of card c to one of their other permanents.
func enchantALand(s *State, c CardID) {
	var aura, land Slot
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		if s.cardAt(m.first()) == c {
			aura = m.first()
		} else {
			land = m.first()
		}
	}
	s.perms[aura].attached = land
	s.Step()
}

// TestTargetBeforeTheLands: the target is chosen before mana is made (CR 601.2c, 601.2g), so Luminous Rebuke at a tapped creature
// taps two of five Plains and no mana is lost; at an untapped one it taps all five.
func TestTargetBeforeTheLands(t *testing.T) {
	set := cardsettest.Synth(t, "std-fdn")
	for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
		for tapped, want := range map[bool]int{true: 2, false: 5} {
			sc, id := offerScenIn(t, set, cfg, []string{"Plains", "Plains", "Plains", "Plains", "Plains"}, []string{"Luminous Rebuke", "Savannah Lions"}, nil)
			s := sc.s
			if lions := sc.perm(id["Savannah Lions"], 1); tapped {
				s.perms[sc.slot(lions)].flags |= pfTapped
			}
			a, ok := playAt(s, id["Luminous Rebuke"], AkCast)
			if !ok {
				t.Fatal("not offered")
			}
			var d Decision
			for s.Apply(a); ; s.Apply(a) {
				if s.StepInto(&d); d.Kind == DkPriority {
					break
				}
				a = d.Options[0]
			}
			n := 0
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				if s.perms[m.first()].flags&pfTapped != 0 {
					n++
				}
			}
			if n != want || s.pl[0].pool != [kop.NumManaKinds]uint8{} {
				t.Errorf("tapped %v (offerAll %d): %d lands tapped, want %d; pool %v", tapped, cfg.OfferAll, n, want, s.pl[0].pool)
			}
		}
	}
}

// TestTargetBeforeTheLandsRestricted: Tablet of Discovery makes {R}{R} only for instants and sorceries, which the planner doesn't count.
// Run Behind at an untapped creature costs {3}{U}: the Tablet and two lands pay it once the target is chosen.
func TestTargetBeforeTheLandsRestricted(t *testing.T) {
	set := cardsettest.Synth(t, "std-sos")
	for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
		sc, id := offerScenIn(t, set, cfg, []string{"Tablet of Discovery", "Island", "Plains"}, []string{"Run Behind", "Aberrant Manawurm"}, nil)
		sc.perm(id["Aberrant Manawurm"], 1)
		a, ok := playAt(sc.s, id["Run Behind"], AkCast)
		if !ok || !finishPlay(sc.s, a) {
			t.Errorf("offerAll %d: offered %v, or taken back", cfg.OfferAll, ok)
		}
	}
	// the Lecturer is chosen untapped, and then its {G} helps to pay the full price
	for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
		sc, id := offerScenIn(t, set, cfg, []string{"Tablet of Discovery", "Topiary Lecturer", "Island"}, []string{"Run Behind", "Tragedy Feaster"}, nil)
		sc.perm(id["Tragedy Feaster"], 1)
		a, ok := playAt(sc.s, id["Run Behind"], AkCast)
		if !ok {
			t.Fatalf("offerAll %d: Run Behind isn't offered", cfg.OfferAll)
		}
		sc.s.Apply(a)
		var d Decision
		sc.s.StepInto(&d)
		if d.Kind != DkTarget || d.N != 2 {
			t.Errorf("offerAll %d: kind %d with %d targets, want both creatures", cfg.OfferAll, d.Kind, d.N)
		}
	}
}

// TestTargetTooDearIsNotOffered: Icefall Regent makes spells that target it cost {2} more. With one Mountain, Blazing Salvo can't
// target it (CR 601.2h), and Kykar, Wind's Fury has no Spirit to sacrifice for mana.
func TestTargetTooDearIsNotOffered(t *testing.T) {
	set := cardsettest.Synth(t, "tail-04")
	for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
		sc, id := offerScenIn(t, set, cfg, []string{"Mountain", "Kykar, Wind's Fury"}, []string{"Blazing Salvo", "Icefall Regent", "Thornscape Battlemage", "Catapult Fodder"}, nil)
		regent := sc.perm(id["Icefall Regent"], 1)
		sc.perm(id["Thornscape Battlemage"], 1)
		sc.perm(id["Catapult Fodder"], 1)
		a, ok := playAt(sc.s, id["Blazing Salvo"], AkCast)
		if !ok {
			t.Fatalf("offerAll %d: Blazing Salvo isn't offered", cfg.OfferAll)
		}
		sc.s.Apply(a)
		var d Decision
		sc.s.StepInto(&d)
		if d.Kind != DkTarget || d.N != 3 {
			t.Fatalf("offerAll %d: kind %d with %d targets, want 3", cfg.OfferAll, d.Kind, d.N)
		}
		for _, x := range d.Options[:d.N] {
			if Obj(x.Source()) == regent {
				t.Errorf("offerAll %d: Icefall Regent is offered", cfg.OfferAll)
			}
		}
	}
}

// TestNarrowMenuTriesOtherSources: a person's seat, on the menu without Config.OfferAll, is offered Nyxborn Hydra's bestow
// ({X}{G}{G}) with an Eldrazi Spawn to enchant when a Treasure can pay in the Spawn's place, and Fiend Artisan's {X}{B/G} ability
// from untapped lands (CR 601.2g, 602.2b). With one source too few neither is offered.
func TestNarrowMenuTriesOtherSources(t *testing.T) {
	defer func() { DebugBestowWitnessNarrow, DebugXActivationPoolOnly = false, false }()
	for _, tc := range []struct {
		board []string
		hand  []string
		card  string
		kind  ActionKind
		want  bool
	}{
		{[]string{offerSpawn, offerTreasure, offerTreasure}, []string{"Nyxborn Hydra"}, "Nyxborn Hydra", AkBestow, true},
		{[]string{offerSpawn, "Forest", offerTreasure}, []string{"Nyxborn Hydra"}, "Nyxborn Hydra", AkBestow, true},
		{[]string{offerSpawn, offerTreasure}, []string{"Nyxborn Hydra"}, "Nyxborn Hydra", AkBestow, false},
		{[]string{offerSpawn, "Swamp", "Fiend Artisan"}, nil, "Fiend Artisan", AkActivate, true},
		{[]string{offerSpawn, "Mountain", "Fiend Artisan"}, nil, "Fiend Artisan", AkActivate, false},
	} {
		for _, old := range []bool{false, true} {
			for _, keep := range []uint8{0, 3} {
				DebugBestowWitnessNarrow, DebugXActivationPoolOnly = old, old
				cfg := PlayConfig()
				cfg.KeepBest = keep
				sc, id := offerScen(t, cfg, tc.board, tc.hand, nil)
				s := sc.s
				for m := s.ctrlM[0]; m.any(); m = m.rest() {
					s.perms[m.first()].flags &^= pfTapped | pfSick
				}
				a, ok := playAt(s, id[tc.card], tc.kind)
				if ok != (tc.want && !old) {
					t.Errorf("%v, old menu %v, KeepBest %d: offered %v", tc.board, old, keep, ok)
				}
				if ok && !finishPlay(s, a) {
					t.Errorf("%v, KeepBest %d: taken back", tc.board, keep)
				}
			}
		}
	}
}
