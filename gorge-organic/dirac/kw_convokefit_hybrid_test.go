package dirac

import "testing"

// TestImproviseHybridPips: Ulalek, Fused Atrocity ({C/W}{C/U}{C/B}{C/R}{C/G}) while Archway of Innovation gives it improvise, which
// pays none of it. The mana that casts it without improvise casts it still, plain and with the emerge Herigast grants, whatever
// the player announces for the pips (CR 601.2b, 601.2g, 702.126a). Four mana do not.
func TestImproviseHybridPips(t *testing.T) {
	const ulalek, archway, herigast = "Ulalek, Fused Atrocity", "Archway of Innovation", "Herigast, Erupting Nullkite"
	for _, c := range []struct {
		board []string
		want  bool
	}{
		{[]string{offerTreasure, "Swamp", offerSpawn, "Warren Soultrader", "Plains", "Deserted Temple"}, true},
		{[]string{offerTreasure, offerTreasure, "Forest", "Solar Transformer", "Island", "Swamp"}, true},
		{[]string{offerTreasure, "Swamp", "Forest", "Mountain", "Snow-Covered Wastes"}, true},
		{[]string{offerTreasure, "Swamp", "Warren Soultrader", "Plains", "Deserted Temple"}, false},
		{[]string{offerTreasure, "Swamp", "Forest", "Mountain"}, false},
	} {
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, append([]string{"Island", archway, herigast}, c.board...), []string{ulalek}, nil)
		s := sc.s
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		if a, ok := playAt(s, id[archway], AkActivate); !ok || !finishPlay(s, a) {
			t.Fatalf("%v: precondition: Archway of Innovation was not activated", c.board)
		}
		plain, emerge, rnd := false, false, uint32(1)
		var d Decision
		s.StepInto(&d)
		for _, a := range d.Options[:d.N] {
			if s.objs[Obj(a.Source())].card != id[ulalek] {
				continue
			}
			plain, emerge = plain || a.Kind() == AkCast, emerge || a.Kind() == AkMayFlash
			for range 20 {
				if w := randomFinish(s, a, &rnd); w.undos != s.undos || w.sp == 0 {
					t.Errorf("%v: a payment picked at random (kind %d) was taken back", c.board, a.Kind())
					break
				}
			}
		}
		if plain != c.want || emerge != c.want {
			t.Errorf("%v: cast offered %v, emerge offered %v, want %v", c.board, plain, emerge, c.want)
		}
	}
}
