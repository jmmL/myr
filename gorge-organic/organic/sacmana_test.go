package organic

import "testing"

// TestSacManaSeats: SacMana and SacTreasure reach the seats their model plays and no other, and need that model's all_options and planned fees.
func TestSacManaSeats(t *testing.T) {
	decks := sampleDecks(t, 4)
	base := Config{Decks: decks, Batch: 2, Seed: 7, Mulligans: 2, AllOptions: true, OppAllOptions: true,
		Deals: []Deal{{A: 0, B: 1, Seed: 1, Learner: 0}, {A: 0, B: 1, Seed: 2, Learner: 1}}}
	for i, on := range [][]bool{nil, {true, false}, {false, true}, {true, true}, {true, false}, {false, true}} {
		cfg, treasure := base, i > 3
		if treasure {
			cfg.SacTreasure = on
		} else {
			cfg.SacMana = on
		}
		e, _ := newTestEnv(t, cfg)
		for i := range e.slots {
			sl := e.slots[i]
			c := e.gameConfig(sl)
			for p := uint8(0); p < 2; p++ {
				want := on != nil && on[sl.seatModel(p)]
				has, other := c.SacMana, c.SacTreasure
				if treasure {
					has, other = other, has
				}
				if got := has>>p&1 != 0; got != want || other != 0 {
					t.Errorf("%v, Treasures %v: seat %d (model %d) has it: %v", on, treasure, p, sl.seatModel(p), got)
				}
			}
		}
	}
	for name, edit := range map[string]func(*Config){
		"model 0 without all_options": func(c *Config) { c.AllOptions, c.SacMana = false, []bool{true, false} },
		"model 1 without all_options": func(c *Config) { c.OppAllOptions, c.SacMana = false, []bool{false, true} },
		"a third model":               func(c *Config) { c.SacMana = []bool{false, false, true} },
		"Treasures, old fees":         func(c *Config) { c.OldFees, c.SacTreasure = true, []bool{true, true} },
		"Treasures, no all_options":   func(c *Config) { c.AllOptions, c.SacTreasure = false, []bool{true, false} },
		"old fees":                    func(c *Config) { c.OldFees, c.SacMana = true, []bool{true, true} },
	} {
		cfg := base
		edit(&cfg)
		if e, err := New(cfg); err == nil {
			e.Close()
			t.Errorf("%s: accepted", name)
		}
	}
}
