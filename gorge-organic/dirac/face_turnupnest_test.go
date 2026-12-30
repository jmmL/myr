package dirac

import "testing"

// TestTurnUpSearchDoesNotNest: Arena of Glory's "{R}, {T}: Add {R}{R}" makes the
// mana that turns up a manifested Amped Raptor, which a filter search finds. Each node of another
// play's filter search lists the plays too, and must not start that search again:
// two manifested creatures beside Arena of Glory made a menu that took minutes
// (rehearsal, random 5283 of seed 27122620, on the comparison settings).
func TestTurnUpSearchDoesNotNest(t *testing.T) {
	DebugKeepNeutralFilts = true // (the bots' search leaves the exert out)
	defer func() { DebugKeepNeutralFilts = false }()
	cfg := PlayAllConfig()
	cfg.NoElide = true
	sc, _ := offerScen(t, cfg, []string{"Mountain", "Arena of Glory", "Kozilek, the Broken Reality"}, []string{"Amped Raptor"}, nil)
	s := sc.s
	o := s.pl[0].hand[0]
	s.detach(o)
	sl := s.enterFaceDown(sc.k, o, 0, 1)
	s.markFaceDown(sl, false)
	var d Decision
	if _, ok := offeredAction(s, &d, func(a Action) bool { return a.Kind() == AkTurnFaceUp }); !ok {
		t.Fatal("Amped Raptor can't be turned up")
	}
	if !s.turnUpFilterPays(sc.k, 0, sl, 1) {
		t.Fatal("the filter search doesn't find the {1}{R}")
	}
	if s.pool == nil {
		s.pool = new(ForkPool)
	}
	s.pool.inFilt++
	defer func() { s.pool.inFilt-- }()
	if s.turnUpFilterPays(sc.k, 0, sl, 1) {
		t.Error("a filter search runs inside another one")
	}
	DebugTurnUpFilterNests = true
	defer func() { DebugTurnUpFilterNests = false }()
	if !s.turnUpFilterPays(sc.k, 0, sl, 1) {
		t.Error("the mutation switch does nothing")
	}
}
