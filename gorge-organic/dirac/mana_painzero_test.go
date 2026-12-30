package dirac

import "testing"

// TestDamageSourceAtOneLife: Barbarian Ring's "{T}: Add {R}. Barbarian Ring deals 1 damage to you." -- the damage is an effect,
// not a cost, so the ability may be activated at any life total (CR 605.3a, 120.3); 0 life loses at the next state-based
// check (CR 704.5a). A payment uses another source when one exists. "Pay 1 life" is a cost and needs the life (CR 119.4).
func TestDamageSourceAtOneLife(t *testing.T) {
	for _, b := range []struct {
		name        string
		board, hand []string
		card        string
		life, after int16
		want        bool
	}{
		{"the Ring alone at 1 life", []string{"Barbarian Ring"}, []string{"Burst Lightning"}, "Burst Lightning", 1, 0, true},
		{"the Ring alone at 2 life", []string{"Barbarian Ring"}, []string{"Burst Lightning"}, "Burst Lightning", 2, 1, true},
		{"the Ring and a Mountain at 1 life", []string{"Barbarian Ring", "Mountain"}, []string{"Burst Lightning"}, "Burst Lightning", 1, 1, true},
		{"a Mountain and the Ring at 1 life", []string{"Mountain", "Barbarian Ring"}, []string{"Burst Lightning"}, "Burst Lightning", 1, 1, true},
		{"Deep Analysis pays 3 life after the Ring's damage, 3 life", []string{"Barbarian Ring", "Island"}, nil, "Deep Analysis", 3, 0, false},
		{"Deep Analysis at 1 life", []string{"Barbarian Ring", "Island"}, nil, "Deep Analysis", 1, 0, false},
	} {
		t.Run(b.name, func(t *testing.T) {
			var grave []string
			if b.hand == nil {
				grave = []string{b.card}
			}
			cfg := PlayAllConfig()
			cfg.NoElide = true
			sc, id := offerScen(t, cfg, b.board, b.hand, grave)
			s := sc.s
			s.pl[0].life = b.life
			var d Decision
			a, ok := offeredAction(s, &d, func(a Action) bool {
				return a.Kind() != AkPass && a.Kind() != AkActivate && a.Kind() != AkPlayLand && s.objs[Obj(a.Source())].card == id[b.card]
			})
			if ok != b.want {
				t.Fatalf("offered %v, want %v", ok, b.want)
			}
			if !ok {
				return
			}
			s.Apply(a)
			for range 40 {
				if s.StepInto(&d); d.Kind == DkPriority || d.Kind == DkNone {
					break
				}
				s.Apply(d.Options[0])
			}
			if over := d.Kind == DkNone; over != (b.after <= 0) { // the loss is a state-based check's (CR 704.3, 704.5a)
				t.Fatalf("game over %v at %d life", over, s.pl[0].life)
			}
			if s.pl[0].life != b.after {
				t.Fatalf("life %d, want %d", s.pl[0].life, b.after)
			}
		})
	}
}
