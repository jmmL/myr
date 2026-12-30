package dirac

import "testing"

// TestKickAltPaidByLandsAndTaps: on the full menu a two-part Kicker's cast is
// offered when lands and improvise taps pay it together (CR 601.2f, 702.33b,
// 702.126a), and some way to answer it completes the cast. With one artifact
// too few it is not offered.
func TestKickAltPaidByLandsAndTaps(t *testing.T) {
	const card, archway = "Wastescape Battlemage", "Archway of Innovation"
	for _, tc := range []struct {
		name  string
		board []string
		sel   uint8
		want  bool
	}{
		{"{1}{C} and {G}", []string{"Forest", "Snow-Covered Wastes", "Goldvein Pick"}, 1, true},
		{"{1}{C} and {1}{U}", []string{"Island", "Snow-Covered Wastes", "Goldvein Pick", "Vexing Bauble"}, 2, true},
		{"both", []string{"Island", "Forest", "Snow-Covered Wastes", "Goldvein Pick", "Vexing Bauble"}, 3, true},
		{"{1}{C} and {1}{U}, one short", []string{"Island", "Snow-Covered Wastes", "Goldvein Pick"}, 2, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			cfg := PlayAllConfig()
			cfg.NoElide = true
			sc, id := offerScen(t, cfg, append([]string{archway}, tc.board...), []string{card}, nil)
			s := sc.s
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				s.perms[m.first()].flags &^= pfTapped | pfSick
			}
			s.pl[0].pool[1]++ // Archway's {U}
			var d Decision
			a, ok := offeredAction(s, &d, func(a Action) bool { return a.Kind() == AkActivate && s.objs[Obj(a.Source())].card == id[archway] })
			if !ok {
				t.Fatal("Archway's ability is not offered")
			}
			s.Apply(a)
			for s.StepInto(&d); s.sp != 0; s.StepInto(&d) {
				s.Apply(d.Options[0]) // pass
			}
			a, ok = offeredAction(s, &d, func(a Action) bool {
				return a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id[card] && a.Mode()&1 != 0 && a.Target() == kickAltTgtOf(tc.sel)
			})
			if ok != tc.want {
				t.Fatalf("offered %v, want %v", ok, tc.want)
			}
			w := new(State)
			if ok && !s.finishes(&w, a, 0) {
				t.Error("no answer completes the cast")
			}
		})
	}
}

// TestKickAltPoolAndTapsLowerNoLand: floating mana and improvise taps that pay
// the announced part of a two-part Kicker leave the lands alone, whichever part
// it is (CR 601.2b, 702.126a).
func TestKickAltPoolAndTapsLowerNoLand(t *testing.T) {
	const card, archway = "Wastescape Battlemage", "Archway of Innovation"
	for _, tc := range []struct {
		sel  uint8
		pool [6]uint8 // beside Archway's {U}
	}{{1, [6]uint8{4: 1, 5: 1}}, {2, [6]uint8{1: 1, 5: 1}}, {3, [6]uint8{1: 1, 4: 1, 5: 1}}} {
		cfg := PlayConfig()
		cfg.PlanFees = false
		cfg.GorgeAutopaySurface = true
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, []string{archway, "Island", "Forest", "Snow-Covered Wastes", "Goldvein Pick", "Vexing Bauble"}, []string{card}, nil)
		s := sc.s
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		s.pl[0].pool[1]++ // Archway's {U}
		var d Decision
		a, ok := offeredAction(s, &d, func(a Action) bool { return a.Kind() == AkActivate && s.objs[Obj(a.Source())].card == id[archway] })
		if !ok {
			t.Fatal("Archway's ability is not offered")
		}
		s.Apply(a)
		for s.StepInto(&d); s.sp != 0; s.StepInto(&d) {
			s.Apply(d.Options[0]) // pass
		}
		for i, n := range tc.pool {
			s.pl[0].pool[i] = n
		}
		a, ok = offeredAction(s, &d, func(a Action) bool {
			return a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id[card] && a.Mode()&1 != 0 && a.Target() == kickAltTgtOf(tc.sel)
		})
		if !ok {
			t.Errorf("part %d is not offered", tc.sel)
			continue
		}
		s.Apply(a)
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			sl := m.first()
			if n := s.k().t.Cards[s.cardAt(sl)].Name; n != archway && s.perms[sl].flags&pfTapped != 0 {
				t.Errorf("part %d: %s is tapped as the cast begins", tc.sel, n)
			}
		}
	}
}
