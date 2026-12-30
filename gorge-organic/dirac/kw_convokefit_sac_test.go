package dirac

import "testing"

// TestTowerBesideOwnSacrifice: Arbiter of Woe ({4}{B}{B}, sacrifice a creature as an
// additional cost) beside Phyrexian Tower, plain and with the emerge Herigast grants,
// with improvise from Archway of Innovation and without. A creature pays one cost only:
// the emerge cost, the additional cost or the Tower's {B}{B} (CR 601.2g, 601.2h,
// 702.119a). On every board the menu is what a count of the mana and the creatures
// allows, and no way of paying, picked at random, is taken back.
func TestTowerBesideOwnSacrifice(t *testing.T) {
	const arbiter, archway, tower, pick = "Arbiter of Woe", "Archway of Innovation", "Phyrexian Tower", "Goldvein Pick"
	names, values := []string{"Savannah Lions", "Nyxborn Unicorn", "Thought-Knot Seer", "Herigast, Erupting Nullkite"}, []int{1, 2, 4, 9}
	boards, needTower := 0, 0
	for n := range 16 * 4 * 3 * 2 * 2 {
		creatures, n := n%16, n/16
		swamps, n := n%4, n/4
		artifacts, n := 1+n%3, n/3
		hasTower, improvise := n%2 == 1, n/2 == 1
		board, mvs := []string{archway, "Island"}, []int(nil)
		for i, name := range names {
			if creatures>>i&1 == 1 {
				board, mvs = append(board, name), append(mvs, values[i])
			}
		}
		if hasTower {
			board = append(board, tower)
		}
		for range swamps {
			board = append(board, "Swamp")
		}
		for range artifacts {
			board = append(board, pick)
		}
		// pays: {B}{B} from the Swamps and the Tower with a creature to spare, the generic
		// part from those, the artifacts under improvise or else the two blue sources.
		pays := func(generic, spare int) (ok, sac bool) {
			if improvise {
				generic = max(0, generic-artifacts)
			} else {
				generic = max(0, generic-2)
			}
			if swamps >= 2+generic || hasTower && swamps >= 2 && swamps+1 >= 2+generic {
				return true, false
			}
			return hasTower && spare > 0 && swamps+2 >= 2+generic, true
		}
		var plain, emerge bool
		if len(mvs) > 0 {
			ok, sac := pays(4, len(mvs)-1)
			if plain = ok; ok && sac {
				needTower++
			}
		}
		if creatures>>3 == 1 && len(mvs) > 1 {
			for _, mv := range mvs {
				ok, _ := pays(max(0, 4-mv), len(mvs)-2)
				emerge = emerge || ok
			}
		}
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, board, []string{arbiter}, nil)
		s := sc.s
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		if improvise {
			if a, ok := playAt(s, id[archway], AkActivate); !ok || !finishPlay(s, a) {
				t.Fatalf("%v: precondition: Archway of Innovation was not activated (%v)", board, ok)
			}
		}
		boards++
		var d Decision
		s.StepInto(&d)
		var gotPlain, gotEmerge bool
		rnd := uint32(boards)
		for _, a := range d.Options[:d.N] {
			if s.objs[Obj(a.Source())].card != id[arbiter] {
				continue
			}
			gotPlain, gotEmerge = gotPlain || a.Kind() == AkCast, gotEmerge || a.Kind() == AkMayFlash
			for range 4 {
				w := new(State)
				w.CopyFrom(s)
				w.Apply(a)
				var q Decision
				for w.StepInto(&q); q.Kind != DkPriority && q.Kind != DkNone; w.StepInto(&q) {
					rnd = rnd*1664525 + 1013904223
					w.Apply(q.Options[int(rnd>>16)%int(q.N)])
				}
				if w.undos != s.undos || w.sp == 0 {
					t.Errorf("improvise %v, %v: the cast (kind %d) was taken back", improvise, board, a.Kind())
					break
				}
			}
		}
		if gotPlain != plain || gotEmerge != emerge {
			t.Errorf("improvise %v, %v: cast offered %v, want %v; emerge offered %v, want %v", improvise, board, gotPlain, plain, gotEmerge, emerge)
		}
	}
	if boards != 768 || needTower == 0 {
		t.Fatalf("%d boards, %d where only the Tower's sacrifice pays", boards, needTower)
	}
}

// TestImprovisedTapIsSacrificed: an artifact creature that improvises for Arbiter of Woe can also be the creature sacrificed for it,
// and Phyrexian Tower takes the other one (CR 601.2h: the costs are paid in any order). Without a creature for one of the two
// costs the cast is not offered.
func TestImprovisedTapIsSacrificed(t *testing.T) {
	const arbiter, archway, tower, pick, myr = "Arbiter of Woe", "Archway of Innovation", "Phyrexian Tower", "Goldvein Pick", "Frogmyr Enforcer"
	for _, c := range []struct {
		board []string
		want  bool
	}{
		{[]string{tower, "Savannah Lions", myr, pick, pick, pick}, true},
		{[]string{tower, "Savannah Lions", myr, pick, pick}, false},
		{[]string{tower, myr, pick, pick, pick, pick}, false}, // the Tower takes the only creature
		{[]string{tower, myr, myr, pick, pick, pick}, true},   // one improvises and is sacrificed, the other goes to the Tower
		{[]string{tower, myr, myr, pick, pick}, false},
		{[]string{"Swamp", "Swamp", myr, pick, pick, pick}, true},
	} {
		cfg := PlayAllConfig()
		cfg.NoElide = true
		board := append([]string{archway, "Island"}, c.board...)
		sc, id := offerScen(t, cfg, board, []string{arbiter}, nil)
		s := sc.s
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		if a, ok := playAt(s, id[archway], AkActivate); !ok || !finishPlay(s, a) {
			t.Fatalf("%v: precondition: Archway of Innovation was not activated", board)
		}
		offered, rnd := false, uint32(1)
		var d Decision
		s.StepInto(&d)
		for _, a := range d.Options[:d.N] {
			if s.objs[Obj(a.Source())].card != id[arbiter] {
				continue
			}
			offered = true
			for range 20 {
				w := new(State)
				w.CopyFrom(s)
				w.Apply(a)
				var q Decision
				for w.StepInto(&q); q.Kind != DkPriority && q.Kind != DkNone; w.StepInto(&q) {
					rnd = rnd*1664525 + 1013904223
					w.Apply(q.Options[int(rnd>>16)%int(q.N)])
				}
				if w.undos != s.undos || w.sp == 0 {
					t.Errorf("%v: a payment picked at random was taken back", board)
				}
			}
		}
		if offered != c.want {
			t.Errorf("%v: offered %v, want %v", board, offered, c.want)
		}
	}
}

// TestTapFitBesideBaylen: Baylen, the Haymaker taps two untapped tokens for mana, so tokens that make none themselves may have to
// be kept back from improvise, and a split must not hide the payment the other searches find (CR 601.2g, 605.3a).
func TestTapFitBesideBaylen(t *testing.T) {
	const archway, baylen, pick, food = "Archway of Innovation", "Baylen, the Haymaker", "Goldvein Pick", "c_a_food_sac"
	for _, c := range []struct {
		spell string
		board []string
		foods int
		want  bool
	}{
		// Elves, Forest and Baylen, who taps both Spawns, make {G}{G}{G}; the Spawns are sacrificed for {C}{C}.
		{"Overrun", []string{offerSpawn, "Llanowar Elves", baylen, "Forest", offerSpawn}, 0, true},
		{"Overrun", []string{offerSpawn, "Llanowar Elves", baylen, offerSpawn}, 0, false},
		{"Kappa Cannoneer", []string{"Forest", "Elvish Archdruid", offerSpawn, "Llanowar Elves", "Phyrexian Tower", baylen, offerSpawn, "Swamp"}, 0, true},
		// Four Picks and the Swamp pay {5}, Baylen taps the Foods for {U}.
		{"Kappa Cannoneer", []string{baylen, "Swamp", pick, pick, pick, pick, "Savannah Lions"}, 2, true},
		{"Kappa Cannoneer", []string{baylen, "Swamp", pick, pick, pick, "Savannah Lions"}, 2, false},
	} {
		cfg := PlayAllConfig()
		cfg.NoElide = true
		hand := []string{c.spell}
		if c.foods > 0 {
			hand = append(hand, "Bake into a Pie") // brings the Food token's card into the table
		}
		sc, id := offerScen(t, cfg, append([]string{archway, "Island"}, c.board...), hand, nil)
		s := sc.s
		for range c.foods {
			s.objs[sc.perm(id[food], 0)].of |= ofToken
		}
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		if a, ok := playAt(s, id[archway], AkActivate); !ok || !finishPlay(s, a) {
			t.Fatalf("%v: precondition: Archway of Innovation was not activated", c.board)
		}
		offered, rnd := false, uint32(1)
		var d Decision
		s.StepInto(&d)
		for _, a := range d.Options[:d.N] {
			if s.objs[Obj(a.Source())].card != id[c.spell] {
				continue
			}
			offered = true
			for range 20 {
				if w := randomFinish(s, a, &rnd); w.undos != s.undos || w.sp == 0 {
					t.Errorf("%s, %v: a payment picked at random was taken back", c.spell, c.board)
					break
				}
			}
		}
		if offered != c.want {
			t.Errorf("%s, %v, %d Foods: offered %v, want %v", c.spell, c.board, c.foods, offered, c.want)
		}
	}
}

// randomFinish plays a on a copy of s and answers its questions at random.
func randomFinish(s *State, a Action, rnd *uint32) *State {
	w := new(State)
	w.CopyFrom(s)
	w.Apply(a)
	var q Decision
	for w.StepInto(&q); q.Kind != DkPriority && q.Kind != DkNone; w.StepInto(&q) {
		*rnd = *rnd*1664525 + 1013904223
		w.Apply(q.Options[int(*rnd>>16)%int(q.N)])
	}
	return w
}
