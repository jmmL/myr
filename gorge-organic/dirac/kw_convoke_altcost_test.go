package dirac

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestTapsPayAlternativeCosts: a creature or artifact tapped for convoke or
// improvise pays an alternative cost as any other total cost (CR 601.2f,
// 702.51a, 702.126a), with the rest from untapped lands, on the bots' menu.
// Party Thrasher gives noncreature spells cast from exile convoke, a bestowed
// one included (CR 702.103b); Archway of Innovation gives the next spell
// improvise. Each cast is offered with one permanent fewer than its cost only
// where the taps cover it, and never taken back.
func TestTapsPayAlternativeCosts(t *testing.T) {
	const thrasher, archway, pick, wastes = "Party Thrasher", "Archway of Innovation", "Goldvein Pick", "Snow-Covered Wastes"
	const unicorn, fangs, mull, keeper = "Nyxborn Unicorn", "Fangs of Kalonia", "Nulldrifter", "Twisted Riddlekeeper"
	bestow := func(a Action) bool { return a.Kind() == AkBestow }
	mark := func(tgt TCode) func(Action) bool {
		return func(a Action) bool { return a.Kind() == AkCast && a.Target() == tgt }
	}
	emerge := func(a Action) bool { return a.Kind() == AkMayFlash }
	for _, tc := range []struct {
		name, card string
		exile      bool
		board      []string
		is         func(Action) bool
		want       bool
	}{
		{"bestow from exile, convoke", unicorn, true, []string{thrasher, "Plains", "Savannah Lions", "Savannah Lions"}, bestow, true},
		{"bestow from exile, one short", unicorn, true, []string{thrasher, "Plains", "Savannah Lions"}, bestow, false},
		{"bestow from exile, no Thrasher", unicorn, true, []string{"Plains", "Savannah Lions", "Savannah Lions", "Savannah Lions"}, bestow, false},
		{"overload from exile, convoke", fangs, true, []string{thrasher, "Forest", "Forest", "Savannah Lions", "Savannah Lions", "Savannah Lions"}, mark(castOverloadTgt), true},
		{"overload from exile, one short", fangs, true, []string{thrasher, "Forest", "Forest", "Savannah Lions", "Savannah Lions"}, mark(castOverloadTgt), false},
		// a convoked Spawn is not sacrificed for mana too
		{"overload from exile, two Spawns, one short", fangs, true, []string{thrasher, "Forest", "Forest", offerSpawn, offerSpawn}, mark(castOverloadTgt), false},
		{"overload from exile, three Spawns", fangs, true, []string{thrasher, "Forest", "Forest", offerSpawn, offerSpawn, offerSpawn}, mark(castOverloadTgt), true},
		{"bestow, improvise", unicorn, false, []string{archway, "Island", "Plains", "Savannah Lions", pick, pick, pick}, bestow, true},
		{"bestow, improvise, one short", unicorn, false, []string{archway, "Island", "Plains", "Savannah Lions", pick, pick}, bestow, false},
		{"overload, improvise", fangs, false, []string{archway, "Island", "Forest", "Forest", "Savannah Lions", pick, pick, pick, pick}, mark(castOverloadTgt), true},
		{"evoke, improvise", mull, false, []string{archway, "Island", "Island", pick, pick}, mark(castEvokeTgt), true},
		{"evoke, improvise, one short", mull, false, []string{archway, "Island", "Island", pick}, mark(castEvokeTgt), false},
		{"emerge, improvise", keeper, false, []string{archway, "Island", "Island", wastes, "Savannah Lions", pick, pick, pick, pick}, emerge, true},
		// the Spawn is the sacrifice, so it makes no mana as well (CR 601.2h, 702.119a)
		{"emerge, improvise, one Spawn", keeper, false, []string{archway, "Island", "Island", wastes, offerSpawn, pick, pick, pick, pick}, emerge, false},
		{"emerge, improvise, two Spawns", keeper, false, []string{archway, "Island", "Island", wastes, offerSpawn, offerSpawn, pick, pick, pick, pick}, emerge, true},
		{"emerge, improvise, one short", keeper, false, []string{archway, "Island", "Island", wastes, "Savannah Lions", pick, pick, pick}, emerge, false},
	} {
		cfg := PlayAllConfig()
		cfg.NoElide = true
		hand := []string{tc.card}
		sc, id := offerScen(t, cfg, tc.board, hand, nil)
		s := sc.s
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		if tc.exile {
			o := sc.obj(id[tc.card], 0)
			s.place(o, kop.ZoneExile, false)
			*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0, turn: mayWord(s.turn)}
			s.g.nmay++
		}
		if slices.Contains(tc.board, archway) {
			a, ok := playAt(s, id[archway], AkActivate)
			if !ok || !finishPlay(s, a) {
				t.Fatalf("%s: precondition: Archway of Innovation was not activated (%v)", tc.name, ok)
			}
		}
		var d Decision
		s.StepInto(&d)
		var act Action
		got := false
		for _, a := range d.Options[:d.N] {
			if o := Obj(a.Source()); tc.is(a) && s.objs[o].card == id[tc.card] && (s.objs[o].zone == kop.ZoneExile) == tc.exile {
				act, got = a, true
			}
		}
		if got != tc.want {
			t.Errorf("%s: offered %v, want %v", tc.name, got, tc.want)
		}
		if w := new(State); got && !s.finishes(&w, act, 0) {
			t.Errorf("%s: no answers complete the cast", tc.name)
		}
	}
}

// TestConvokedCreatureMakesNoMana: a Llanowar Elves announced for convoke is no
// mana source of the same cast (CR 601.2h, 702.51a). Fangs of Kalonia's overload
// ({4}{G}{G}) from exile with six permanents, one of them a second Elves, taps all
// six however the taps are announced.
func TestConvokedCreatureMakesNoMana(t *testing.T) {
	const fangs, elves = "Fangs of Kalonia", "Llanowar Elves"
	board := []string{"Party Thrasher", elves, elves, "Forest", "Savannah Lions", "Savannah Lions"}
	cfg := PlayAllConfig()
	cfg.NoElide = true
	sc, id := offerScen(t, cfg, board, []string{fangs}, nil)
	s := sc.s
	o := sc.obj(id[fangs], 0)
	s.place(o, kop.ZoneExile, false)
	*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0, turn: mayWord(s.turn)}
	s.g.nmay++
	var d Decision
	s.StepInto(&d)
	want := MakeAction(AkCast, TCode(o), castOverloadTgt, castMayPlay)
	if !hasOption(&d, want) {
		t.Fatal("the overload is not offered")
	}
	undos, usedElves := s.undos, false
	for s.Apply(want); ; {
		s.StepInto(&d)
		if d.Kind == DkPriority || d.Kind == DkNone {
			break
		}
		a := d.Options[0]
		if d.Kind == DkChoose && d.Sub == ChGenConvoke {
			// the Thrasher, one Elves and both Lions, then done
			i := slices.IndexFunc(d.Options[:d.N], func(x Action) bool {
				if x.Kind() == AkDone {
					return false
				}
				c := s.objs[Obj(x.Source())].card
				return c != id[elves] || !usedElves
			})
			if i < 0 {
				i = slices.IndexFunc(d.Options[:d.N], func(x Action) bool { return x.Kind() == AkDone })
			}
			a = d.Options[i]
			usedElves = usedElves || a.Kind() != AkDone && s.objs[Obj(a.Source())].card == id[elves]
		}
		s.Apply(a)
	}
	if s.undos != undos || s.sp != 1 || !usedElves {
		t.Fatalf("the cast was not completed (undos %d, stack %d, Elves convoked %v)", s.undos-undos, s.sp, usedElves)
	}
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		if s.perms[m.first()].flags&pfTapped == 0 {
			t.Errorf("%s is untapped: five permanents paid a cost of six", s.k().t.Cards[s.cardAt(m.first())].Name)
		}
	}
}

// TestConvokedSpawnNotSacrificed: an Eldrazi Spawn announced for convoke is not also
// sacrificed for mana by a cast that may spend mana of any type or any colour (CR
// 601.2h, 702.51a). Overrun ({2}{G}{G}{G}), an opponent's card in exile, takes five
// permanents out of six whichever creature is announced.
func TestConvokedSpawnNotSacrificed(t *testing.T) {
	const overrun = "Overrun"
	board := []string{"Party Thrasher", offerSpawn, offerSpawn, "Mountain", "Mountain", "Mountain"}
	for _, kind := range []uint8{kop.MayPlayAnyType, kop.MayPlayIgnoreColor} {
		for pick := range 3 {
			cfg := PlayAllConfig()
			cfg.NoElide = true
			// Bloodsoaked Insight is there for its permission, whose record the test writes
			sc, id := offerScen(t, cfg, board, []string{overrun}, []string{"Bloodsoaked Insight"})
			s := sc.s
			o := sc.obj(id[overrun], 1)
			s.place(o, kop.ZoneExile, false)
			*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0, turn: mayWord(s.turn), kind: kind}
			s.g.nmay++
			start := new(State)
			start.CopyFrom(s)
			var d Decision
			s.StepInto(&d)
			i := slices.IndexFunc(d.Options[:d.N], func(x Action) bool { return x.Kind() == AkCast && Obj(x.Source()) == o })
			if i < 0 {
				t.Fatalf("kind %d: Overrun is not offered", kind)
			}
			undos, announced := s.undos, false
			for s.Apply(d.Options[i]); ; {
				s.StepInto(&d)
				if d.Kind == DkPriority || d.Kind == DkNone {
					break
				}
				i = 0
				if d.Kind == DkChoose && d.Sub == ChGenConvoke {
					i = slices.IndexFunc(d.Options[:d.N], func(x Action) bool { return x.Kind() == AkDone })
					if !announced {
						i, announced = pick, true
					}
				}
				s.Apply(d.Options[i])
			}
			if s.undos != undos || s.sp != 1 || !announced {
				t.Fatalf("kind %d, creature %d: the cast was not completed (undos %d, stack %d, announced %v)", kind, pick, s.undos-undos, s.sp, announced)
			}
			used := 0
			for m := start.ctrlM[0]; m.any(); m = m.rest() {
				ob := s.objs[start.perms[m.first()].obj]
				if ob.zone != kop.ZoneBattlefield || s.perms[ob.slot].flags&pfTapped != 0 {
					used++
				}
			}
			if used != 5 {
				t.Errorf("kind %d, creature %d: %d permanents paid a cost of five", kind, pick, used)
			}
		}
	}
}

// TestConvokeAroundManaSource: Overrun ({2}{G}{G}{G}, mana of any type) is offered when
// it needs the Party Thrasher and the Savannah Lions tapped for convoke and the
// Eldrazi Spawn that lies between them sacrificed for mana (CR 601.2g, 702.51a).
func TestConvokeAroundManaSource(t *testing.T) {
	overrunFromExile(t, 0, []string{"Party Thrasher", offerSpawn, "Savannah Lions", "Mountain", "Mountain"}, true)
}

// TestConvokeBesideTower: Party Thrasher, Phyrexian Tower, two Llanowar Elves and an
// Eldrazi Spawn pay for Overrun with mana of any type, in any battlefield order. So do
// four of them: an Elves taps for {G} and is then sacrificed for {B}{B} (CR 601.2g,
// 605.3a). Three do not.
func TestConvokeBesideTower(t *testing.T) {
	const thrasher, tower, elves = "Party Thrasher", "Phyrexian Tower", "Llanowar Elves"
	overrunFromExile(t, 0, []string{thrasher, tower, elves, offerSpawn, elves}, true)
	overrunFromExile(t, 0, []string{tower, thrasher, elves, elves, offerSpawn}, true)
	overrunFromExile(t, 0, []string{thrasher, offerSpawn, elves, elves, tower}, true)
	overrunFromExile(t, 0, []string{thrasher, tower, elves, offerSpawn}, true)
	overrunFromExile(t, 0, []string{thrasher, tower, elves}, false)
	overrunFromExile(t, 0, []string{tower, elves, offerSpawn}, false)
}

// TestConvokedElfStillCounted: Elvish Archdruid's {G} for each Elf you control counts
// the Elf tapped for convoke (CR 702.51a). Four permanents pay five mana, three do not.
func TestConvokedElfStillCounted(t *testing.T) {
	overrunFrom(t, 0, 0, []string{"Party Thrasher", "Dwynen's Elite", "Elvish Archdruid", "Forest"}, true)
	overrunFrom(t, 0, 0, []string{"Party Thrasher", "Savannah Lions", "Elvish Archdruid", "Forest"}, false)
	// The red Party Thrasher convokes and Bloom Tender still makes {R} and {G}.
	overrunFromExile(t, 0, []string{"Party Thrasher", "Llanowar Elves", "Bloom Tender", "Forest"}, true)
	overrunFromExile(t, 0, []string{"Party Thrasher", "Llanowar Elves", "Bloom Tender"}, false)
}

// TestConvokedElfCountedBesideTower: the same where a creature must be kept for Phyrexian
// Tower's {B}{B} (kw_convokefit.go). Rise of the Dark Realms ({7}{B}{B}) takes a Forest,
// the Thrasher and two others convoking, the Archdruid's {G}{G}{G}, and the Archdruid
// then sacrificed to the Tower: {G}{G} is one short.
func TestConvokedElfCountedBesideTower(t *testing.T) {
	const rise, elite, lions = "Rise of the Dark Realms", "Dwynen's Elite", "Savannah Lions"
	exiledFrom(t, rise, 0, 0, []string{"Party Thrasher", elite, elite, "Elvish Archdruid", "Phyrexian Tower", "Forest"}, true)
	exiledFrom(t, rise, 0, 0, []string{"Party Thrasher", elite, lions, "Elvish Archdruid", "Phyrexian Tower", "Forest"}, false)
}

// TestImprovisedElfStillCounted: Elvish Archdruid counts Barkform Harvester, an artifact
// with changeling, while it is tapped for the improvise Archway of Innovation gives
// Overrun ({2}{G}{G}{G}) (CR 702.126a). The cast offered is completed, not taken back.
func TestImprovisedElfStillCounted(t *testing.T) {
	const archway, harvester, pick, overrun = "Archway of Innovation", "Barkform Harvester", "Goldvein Pick", "Overrun"
	for _, tc := range []struct {
		board []string
		want  bool
	}{
		{[]string{archway, "Island", "Forest", harvester, pick, "Elvish Archdruid"}, true},
		{[]string{archway, "Island", "Forest", pick, pick, "Elvish Archdruid"}, false},
	} {
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, tc.board, []string{overrun}, nil)
		s := sc.s
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		if a, ok := playAt(s, id[archway], AkActivate); !ok || !finishPlay(s, a) {
			t.Fatalf("precondition: Archway of Innovation was not activated (%v)", ok)
		}
		var d Decision
		s.StepInto(&d)
		i := slices.IndexFunc(d.Options[:d.N], func(a Action) bool {
			return a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id[overrun]
		})
		if (i >= 0) != tc.want {
			t.Errorf("%v: Overrun offered %v, want %v", tc.board, i >= 0, tc.want)
		}
		if i < 0 {
			continue
		}
		undos := s.undos
		for s.Apply(d.Options[i]); ; {
			s.StepInto(&d)
			if d.Kind == DkPriority || d.Kind == DkNone {
				break
			}
			s.Apply(d.Options[0]) // both artifacts are announced
		}
		if s.undos != undos || s.sp != 1 {
			t.Errorf("%v: the cast was not completed (undos %d, stack %d)", tc.board, s.undos-undos, s.sp)
		}
	}
}

// TestConvokeForeignCard: the convoke Party Thrasher gives "noncreature spells you
// cast from exile" reaches an opponent's card, whose caster controls the spell (CR
// 601.2a, 702.51a).
func TestConvokeForeignCard(t *testing.T) {
	overrunFromExile(t, 1, []string{"Party Thrasher", "Savannah Lions", "Mountain", "Mountain", "Mountain"}, true)
	overrunFromExile(t, 1, []string{"Party Thrasher", "Savannah Lions", "Mountain", "Mountain"}, false)
	overrunFromExile(t, 1, []string{"Savannah Lions", "Savannah Lions", "Mountain", "Mountain", "Mountain"}, false)
}

// overrunFromExile is overrunFrom with mana of any type.
func overrunFromExile(t *testing.T, owner uint8, board []string, want bool) {
	t.Helper()
	overrunFrom(t, owner, kop.MayPlayAnyType, board, want)
}

// overrunFrom checks whether player 0 is offered Overrun ({2}{G}{G}{G}), owner's card in
// exile, through a permission with the riders kind.
func overrunFrom(t *testing.T, owner, kind uint8, board []string, want bool) {
	t.Helper()
	exiledFrom(t, "Overrun", owner, kind, board, want)
}

// exiledFrom is overrunFrom for the card named.
func exiledFrom(t *testing.T, card string, owner, kind uint8, board []string, want bool) {
	t.Helper()
	s, o, _ := exiledScen(t, card, owner, kind, board)
	var d Decision
	s.StepInto(&d)
	if got := slices.ContainsFunc(d.Options[:d.N], func(x Action) bool { return x.Kind() == AkCast && Obj(x.Source()) == o }); got != want {
		t.Errorf("%v: %s offered %v, want %v", board, card, got, want)
	}
}

// exiledScen is the board with the card named exiled and playable by player 0.
func exiledScen(t *testing.T, card string, owner, kind uint8, board []string) (*State, Obj, map[string]CardID) {
	t.Helper()
	cfg := PlayAllConfig()
	cfg.NoElide = true
	sc, id := offerScen(t, cfg, board, []string{card}, []string{"Bloodsoaked Insight"})
	s := sc.s
	o := sc.obj(id[card], owner)
	s.place(o, kop.ZoneExile, false)
	*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0, turn: mayWord(s.turn), kind: kind}
	s.g.nmay++
	return s, o, id
}

// TestImprovisePaysEscape: the taps of the improvise Archway of Innovation gives the
// next spell pay Nethergoyf's escape cost ({2}{B}) as any other total cost (CR 601.2f,
// 702.126a, 702.138a), with untapped lands for the rest, on the bots' menu.
func TestImprovisePaysEscape(t *testing.T) {
	const archway, goyf, pick = "Archway of Innovation", "Nethergoyf", "Goldvein Pick"
	for _, tc := range []struct {
		board []string
		want  bool
	}{
		{[]string{archway, "Island", "Swamp", pick, pick}, true},
		{[]string{archway, "Island", "Swamp", pick}, false},
	} {
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, tc.board, nil, []string{goyf, "Savannah Lions", pick, "Forest", "Burst Lightning"})
		s := sc.s
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		if a, ok := playAt(s, id[archway], AkActivate); !ok || !finishPlay(s, a) {
			t.Fatalf("precondition: Archway of Innovation was not activated (%v)", ok)
		}
		var d Decision
		s.StepInto(&d)
		i := slices.IndexFunc(d.Options[:d.N], isEscapeCastAction)
		if (i >= 0) != tc.want {
			t.Errorf("%v: escape offered %v, want %v", tc.board, i >= 0, tc.want)
		}
		if w := new(State); i >= 0 && !s.finishes(&w, d.Options[i], 0) {
			t.Errorf("%v: no answers complete the cast", tc.board)
		}
	}
}

// TestLateConvokeKeepsThePlan: a spell cast from exile beside Party Thrasher is
// paid by a whole plan for what the convoked creatures leave (CR 601.2g, 702.51a).
// For Meteoric Mace ({4}{R}{R}) the Thrasher and two Eldrazi Spawn pay three, and the
// Treasure and two Forests the rest, so three Forests stay untapped. The manual
// window (DebugLateConvokeWindow) taps two Forests more for nothing.
func TestLateConvokeKeepsThePlan(t *testing.T) {
	const mace, forest = "Meteoric Mace", "Forest"
	defer func() { DebugLateConvokeWindow = false }()
	for _, window := range []bool{false, true} {
		if notSolver(PlayAllConfig(), window) {
			continue
		}
		DebugLateConvokeWindow = window
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, []string{"Party Thrasher", offerSpawn, offerSpawn, forest, forest, forest, forest, forest, offerTreasure}, []string{mace}, nil)
		s := sc.s
		o := sc.obj(id[mace], 0)
		s.place(o, kop.ZoneExile, false)
		*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0, turn: mayWord(s.turn)}
		s.g.nmay++
		undos := s.undos
		var d Decision
		s.StepInto(&d)
		i := slices.IndexFunc(d.Options[:d.N], func(x Action) bool { return x.Kind() == AkCast && Obj(x.Source()) == o })
		if i < 0 {
			t.Fatal("Meteoric Mace is not offered")
		}
		announced := 0
		for s.Apply(d.Options[i]); ; {
			s.StepInto(&d)
			if d.Kind == DkPriority || d.Kind == DkNone {
				break
			}
			i = 0
			if d.Kind == DkChoose && d.Sub == ChGenConvoke {
				if i = slices.IndexFunc(d.Options[:d.N], func(x Action) bool { return x.Kind() != AkDone }); i < 0 {
					i = 0 // every creature is announced: done
				} else {
					announced++
				}
			}
			s.Apply(d.Options[i])
		}
		if s.undos != undos || s.objs[o].zone != kop.ZoneStack || announced != 3 {
			t.Fatalf("window %v: the cast was not completed (undos %d, announced %d)", window, s.undos-undos, announced)
		}
		open, want := 0, 3
		if window {
			want = 1
		}
		for m := s.ctrlM[0].and(s.occ); m.any(); m = m.rest() {
			if p := &s.perms[m.first()]; s.objs[p.obj].card == id[forest] && p.flags&pfTapped == 0 {
				open++
			}
		}
		if open != want {
			t.Errorf("window %v: %d Forests stay untapped, want %d", window, open, want)
		}
	}
}

// TestKickedCastTheTapsPay: Party Thrasher gives a kicked spell cast from exile convoke, and its creatures can pay all of it. In the
// comparison with gorge no mana is made as the cast begins (Burst Lightning, {4}{R}, beside five Mountains), unless the creatures
// lack the colours, whatever mana the permission lets the rest be paid with (Orim's Chant, {W}{W}, with two red creatures). With no
// creature announced and no other mana the cast is reversed before its target is asked (Expel the Unworthy; CR 601.2, 733.1).
func TestKickedCastTheTapsPay(t *testing.T) {
	const thrasher, lions, mtn = "Party Thrasher", "Savannah Lions", "Mountain"
	defer func() { DebugKickTapsLowered = false }()
	cast := func(card string, rider uint8, board []string) (*State, *Decision) {
		cfg := LockstepConfig(SurfaceFull)
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, board, []string{card}, []string{"Bloodsoaked Insight"}) // (a card with such a permission, or its rider is not read)
		s := sc.s
		o := sc.obj(id[card], 0)
		s.place(o, kop.ZoneExile, false)
		*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0, turn: mayWord(s.turn), kind: rider}
		s.g.nmay++
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		d := new(Decision)
		s.StepInto(d)
		i := slices.IndexFunc(d.Options[:d.N], func(a Action) bool {
			return a.Kind() == AkCast && Obj(a.Source()) == o && a.Mode()&1 != 0 // seat-ok: a cast-mode bit
		})
		if i < 0 {
			t.Fatalf("the kicked %s is not offered: %v kind %v", card, d.Options[:d.N], d.Kind)
		}
		s.Apply(d.Options[i])
		s.StepInto(d)
		return s, d
	}
	made := func(s *State) bool { return s.pl[0].pool != [6]uint8{} }
	for _, old := range []bool{false, true} {
		DebugKickTapsLowered = old
		if s, _ := cast("Burst Lightning", 0, []string{thrasher, lions, lions, lions, lions, mtn, mtn, mtn, mtn, mtn}); made(s) != old {
			t.Errorf("Burst Lightning, old way %v: mana made before the cast %v", old, made(s))
		}
		if s, _ := cast("Orim's Chant", kop.MayPlayAnyType, []string{thrasher, thrasher, mtn, mtn}); !made(s) {
			t.Errorf("Orim's Chant, old way %v: no mana made before the cast", old)
		}
		s, d := cast("Expel the Unworthy", 0, []string{thrasher, lions, lions, lions, lions})
		if d.Kind != DkChoose || d.Options[0].Kind() != AkDone {
			t.Fatalf("no convoke question: %v", d.Options[:d.N])
		}
		undos := s.undos
		s.Apply(d.Options[0]) // no creature
		s.StepInto(d)
		if old && d.Kind != DkTarget || !old && (d.Kind != DkPriority || s.undos != undos+1) {
			t.Errorf("Expel the Unworthy, old way %v: the next question is of kind %v, %d casts taken back", old, d.Kind, s.undos-undos)
		}
	}
}
