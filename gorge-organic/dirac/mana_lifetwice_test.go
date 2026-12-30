package dirac

import "testing"

// TestLifeIsSpentOnce: a player can't pay more life than they have (CR 119.4), and the damage or life of the mana abilities
// comes first (CR 601.2g, 601.2h). So what a source takes, what the {B} pips take, a fixed "pay N life" and an announced X are
// all drawn from one life total: whatever is answered, a cast that completes ends at 0 life or more.
func TestLifeIsSpentOnce(t *testing.T) {
	for _, b := range []struct {
		name               string
		board, hand, grave []string
		card               string
		life               int16
		want               bool
	}{
		{"Nighthawk with K'rrik: the Ring's damage and 4 life", []string{"K'rrik, Son of Yawgmoth", "Barbarian Ring"}, []string{"Vampire Nighthawk"}, nil, "Vampire Nighthawk", 4, false},
		{"Nighthawk with K'rrik: the Ring's damage and 4 of 5 life", []string{"K'rrik, Son of Yawgmoth", "Barbarian Ring"}, []string{"Vampire Nighthawk"}, nil, "Vampire Nighthawk", 5, true},
		{"Nighthawk with K'rrik: a Forest and 4 life", []string{"K'rrik, Son of Yawgmoth", "Forest"}, []string{"Vampire Nighthawk"}, nil, "Vampire Nighthawk", 4, true},
		{"Nighthawk with K'rrik: Ring, Swamp, 4 life", []string{"K'rrik, Son of Yawgmoth", "Barbarian Ring", "Swamp"}, []string{"Vampire Nighthawk"}, nil, "Vampire Nighthawk", 4, true},
		{"Nighthawk with K'rrik: Ring, Swamp, 3 life", []string{"K'rrik, Son of Yawgmoth", "Barbarian Ring", "Swamp"}, []string{"Vampire Nighthawk"}, nil, "Vampire Nighthawk", 3, true},
		{"Toxic Deluge with K'rrik", []string{"K'rrik, Son of Yawgmoth", "Forest", "Forest"}, []string{"Toxic Deluge"}, nil, "Toxic Deluge", 5, true},
		{"Toxic Deluge with K'rrik and a Swamp", []string{"K'rrik, Son of Yawgmoth", "Forest", "Forest", "Swamp"}, []string{"Toxic Deluge"}, nil, "Toxic Deluge", 5, true},
		{"Toxic Deluge with K'rrik at 1 life", []string{"K'rrik, Son of Yawgmoth", "Forest", "Forest"}, []string{"Toxic Deluge"}, nil, "Toxic Deluge", 1, false},
		{"Toxic Deluge with a Ring", []string{"Barbarian Ring", "Forest", "Swamp"}, []string{"Toxic Deluge"}, nil, "Toxic Deluge", 3, true},
		{"Deep Analysis: 3 life and the Ring's damage", []string{"Barbarian Ring", "Island"}, nil, []string{"Deep Analysis"}, "Deep Analysis", 3, false},
		{"Deep Analysis: 4 life", []string{"Barbarian Ring", "Island"}, nil, []string{"Deep Analysis"}, "Deep Analysis", 4, true},
		{"Deep Analysis: 3 life, no Ring", []string{"Forest", "Island"}, nil, []string{"Deep Analysis"}, "Deep Analysis", 3, true},
	} {
		t.Run(b.name, func(t *testing.T) {
			cfg := PlayAllConfig()
			cfg.NoElide = true
			sc, id := offerScen(t, cfg, b.board, b.hand, b.grave)
			s := sc.s
			s.pl[0].life = b.life
			var d, f Decision
			s.StepInto(&d)
			w, r, plays, low := new(State), coverRNG(26), 0, b.life
			for _, a := range d.Options[:d.N] {
				if a.Kind() == AkPass || a.Kind() == AkActivate || a.Kind() == AkPlayLand || s.objs[Obj(a.Source())].card != id[b.card] {
					continue
				}
				plays++
				undone := 0
				for range 300 {
					w.CopyFrom(s)
					w.Apply(a)
					undos := w.undos
					for range 80 {
						if w.StepInto(&f); f.Kind == DkPriority || f.Kind == DkNone {
							break
						}
						w.Apply(f.Options[r.n(int(f.N))])
					}
					if w.undos != undos {
						undone++
						continue
					}
					low = min(low, w.pl[0].life)
				}
				if undone != 0 {
					t.Errorf("%d of 300 taken back", undone)
				}
			}
			if plays > 0 != b.want {
				t.Errorf("offered %d times, want offered: %v", plays, b.want)
			}
			if low < 0 {
				t.Errorf("a cast ends at %d life", low)
			}
			t.Logf("plays %d, lowest life %d", plays, low)
		})
	}
}
