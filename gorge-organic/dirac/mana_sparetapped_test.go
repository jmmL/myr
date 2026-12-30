package dirac

import "testing"

// TestImprovisedCastKeepsTheLastLife: at 1 life three artifacts tapped for improvise pay {3}, and the Treasure makes the {U} that
// Cephalid Coliseum would make for 1 damage (CR 601.2g). At 2 life one Coliseum may be used, and not two.
func TestImprovisedCastKeepsTheLastLife(t *testing.T) {
	const archway, pick, coliseum = "Archway of Innovation", "Goldvein Pick", "Cephalid Coliseum"
	paid := func(spell string, life int16, picks int, board ...string) int16 {
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, append([]string{"Island", archway}, board...), []string{spell}, nil)
		s := sc.s
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		if a, ok := playAt(s, id[archway], AkActivate); !ok || !finishPlay(s, a) || s.pl[0].life != 20 {
			t.Fatal("precondition: Archway of Innovation was not activated with the Island")
		}
		s.pl[0].life = life
		a, ok := playAt(s, id[spell], AkCast)
		if !ok {
			t.Fatalf("precondition: %s is not offered", spell)
		}
		undos := s.undos
		s.Apply(a)
		var d Decision
		n := 0
		for s.StepInto(&d); d.Kind != DkPriority && d.Kind != DkNone; s.StepInto(&d) {
			b := d.Options[0]
			for _, x := range d.Options[:d.N] {
				if d.Sub != ChGenConvoke {
					break
				}
				if x.Kind() == AkDone && n == picks {
					b = x
				} else if x.Kind() != AkDone && n < picks && s.objs[Obj(x.Source())].card == id[pick] {
					b = x
				}
			}
			if d.Sub == ChGenConvoke {
				n++
			}
			s.Apply(b)
		}
		if s.undos != undos {
			t.Fatalf("%s, %v: taken back", spell, board)
		}
		return s.pl[0].life
	}
	for _, c := range []struct {
		spell string // {3}{U}, {3}{U/B}
		life  int16
		picks int
		board []string
		want  int16
	}{
		{"Deep Analysis", 1, 3, []string{offerTreasure, coliseum, pick, pick, pick}, 1},
		{"Waterlogged Teachings", 1, 3, []string{coliseum, offerTreasure, pick, pick, pick}, 1},
		{"Deep Analysis", 2, 2, []string{coliseum, coliseum, offerTreasure, pick, pick}, 1},
	} {
		if got := paid(c.spell, c.life, c.picks, c.board...); got != c.want {
			t.Errorf("%s at %d life, %v: %d life left, want %d", c.spell, c.life, c.board, got, c.want)
		}
	}
	if DebugSolver {
		return
	}
	DebugTappedSpendsLife = true
	defer func() { DebugTappedSpendsLife = false }()
	if got := paid("Deep Analysis", 1, 3, offerTreasure, coliseum, pick, pick, pick); got > 0 {
		t.Error("mutation: the payment keeps the last life without tappedSpare")
	}
}

// TestExiledCastKeepsTheLastLife: Mind Drill Assailant ({2}{U/B}{U/B}) cast from exile at 1 life beside Cephalid Coliseum and four basics
// that pay it (CR 601.2g). Its mana is made before the pips are asked for.
func TestExiledCastKeepsTheLastLife(t *testing.T) {
	life := func() (low int16) {
		s, o, _ := exiledScen(t, "Mind Drill Assailant", 0, 0, []string{"Cephalid Coliseum", "Island", "Swamp", "Mountain", "Forest"})
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		s.pl[0].life, low = 1, 1
		var d Decision
		s.StepInto(&d)
		casts, rnd := 0, uint32(1)
		for _, a := range d.Options[:d.N] {
			if a.Kind() != AkCast || Obj(a.Source()) != o {
				continue
			}
			casts++
			for range 20 {
				w := randomFinish(s, a, &rnd)
				if low = min(low, w.pl[0].life); w.pl[0].life > 0 && (w.sp == 0 || w.undos != s.undos) {
					t.Error("the cast was taken back")
				}
			}
		}
		if casts == 0 {
			t.Fatal("precondition: the cast from exile is not offered")
		}
		return low
	}
	if got := life(); got != 1 {
		t.Errorf("%d life left, want 1", got)
	}
	if DebugSolver {
		return // the switches are the old payment's
	}
	DebugTappedSpendsLife, DebugOfferLastLife = true, true // (the menu drops a cast that is always taken back)
	defer func() { DebugTappedSpendsLife, DebugOfferLastLife = false, false }()
	if life() > 0 {
		t.Error("mutation: the payment keeps the last life without lowerSpare")
	}
}
