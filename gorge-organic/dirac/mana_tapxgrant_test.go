package dirac

import "testing"

// Azlask's {W}{U}{B}{R}{G} when a creature has to tap for its granted mana and
// then be sacrificed to Phyrexian Tower for {B}{B} (CR 602.2b, 605.3a): beside a
// filter land (Arena of Glory) as beside a Mountain, on the bots' settings and
// on the comparison's. One mana short, it is not offered.
func TestTappedCreatureSacrificedBesideFilter(t *testing.T) {
	const azlask, thief, tower, arena = "Azlask, the Swelling Scourge", "Thief of Existence", "Phyrexian Tower", "Arena of Glory"
	cfgs := []struct {
		name string
		cfg  Config
	}{
		{"PlayAll", PlayAllConfig()}, {"Full", LockstepConfig(SurfaceFull)}, {"Autopay", LockstepConfig(SurfaceAutopay)},
	}
	for _, tc := range []struct {
		name  string
		board []string
		want  bool
	}{
		{"filter", []string{"Forest", tower, ccPath, arena, thief, azlask}, true},
		{"filter, three Forests", []string{"Forest", "Forest", "Forest", tower, ccPath, arena, thief, azlask}, true},
		{"no filter", []string{"Forest", tower, ccPath, "Mountain", thief, azlask}, true},
		// the tap-another search's script is one step here; the rest of the payment is a further prefix
		{"filter, two more taps", []string{"Island", ccPath, thief, tower, azlask, arena}, true},
		{"filter and a Treasure", []string{arena, "Basking Broodscale", ccPath, azlask, offerTreasure, tower}, true},
		{"filter, no Forest", []string{tower, ccPath, arena, thief, azlask}, false},
		{"filter, no grants", []string{"Forest", tower, arena, thief, azlask}, false},
	} {
		for _, c := range cfgs {
			t.Run(tc.name+"/"+c.name, func(t *testing.T) {
				cfg := c.cfg
				cfg.NoElide = true
				sc, _ := offerScen(t, cfg, tc.board, nil, nil)
				s := sc.s
				for m := s.ctrlM[0]; m.any(); m = m.rest() {
					s.perms[m.first()].flags &^= pfTapped | pfSick
				}
				var d Decision
				s.StepInto(&d)
				var play Action
				got := false
				for _, a := range d.Options[:d.N] {
					if a.Kind() == AkActivate && sc.k.t.Cards[s.objs[Obj(a.Source())].card].Name == azlask {
						play, got = a, true
					}
				}
				if got != tc.want {
					t.Fatalf("offered %v, want %v", got, tc.want)
				}
				if !got {
					return
				}
				undos := s.undos
				for n := 0; n < 50; n++ {
					s.Apply(play)
					s.StepInto(&d)
					if d.Kind == DkPriority || d.Kind == DkNone {
						break
					}
					play = d.Options[0]
				}
				if s.undos != undos || s.sp == 0 {
					t.Fatalf("taken back: %d undone, %d on the stack", s.undos-undos, s.sp)
				}
			})
		}
	}
}
