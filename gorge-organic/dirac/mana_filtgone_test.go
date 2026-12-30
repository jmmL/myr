package dirac

import "testing"

// TestFilterGapGone: Three Tree Mascot ({1}: one mana of any color) is a filter the
// payment search holds by its slot. Phyrexian Tower sacrifices it, and the token a
// trigger makes takes the slot: building the menu read the token as the filter and
// panicked. So did the granted-mana search with Bloom Tender. Every play offered is made, too.
func TestFilterGapGone(t *testing.T) {
	ygra := []string{"Forest", "Ygra, Eater of All", "Three Tree Mascot", "Camellia, the Seedmiser", "Phyrexian Tower", "Thought-Knot Seer", "Arena of Glory"}
	tender := []string{"Phyrexian Tower", "Path of Annihilation", "Bloom Tender", "Skittering Precursor"}
	for _, c := range []struct {
		card  string
		board []string
	}{
		{"Solemn Simulacrum", ygra},
		{"Crabomination", ygra},
		{"Writhing Chrysalis", ygra},
		{"Solemn Simulacrum", []string{"Forest", "Skittering Precursor", "Three Tree Mascot", "Phyrexian Tower", "Mountain"}},
		{"Writhing Chrysalis", []string{"Forest", "Skittering Precursor", "Three Tree Mascot", "Phyrexian Tower", "Mountain"}},
		{"Titans' Vanguard", []string{"Forest", "Skittering Precursor", "Three Tree Mascot", "Phyrexian Tower", "Mountain"}},
		{"Titans' Vanguard", tender},
		{"Wurmcoil Larva", tender},
		{"Writhing Chrysalis", tender},
	} {
		for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
			cfg.NoElide = true
			sc, _ := offerScen(t, cfg, c.board, []string{c.card}, nil)
			var d, f Decision
			sc.s.StepInto(&d)
			w := new(State)
			for _, a := range d.Options[:d.N] {
				w.CopyFrom(sc.s)
				w.Apply(a)
				w.StepInto(&f)
			}
		}
	}
}

// TestHasteLandBesidePaymentTrigger: Arena of Glory's exert is offered when the
// creature spell's payment queues a trigger, which goes on the stack above it.
func TestHasteLandBesidePaymentTrigger(t *testing.T) {
	for _, early := range []bool{false, true} {
		DebugPayTriggersEarly = early
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, []string{"Mountain", "Swamp", "Arena of Glory", "Phyrexian Tower", "Solemn Simulacrum"}, []string{"Wurmcoil Larva"}, nil)
		var d Decision
		_, ok := offeredAction(sc.s, &d, func(a Action) bool {
			return a.Kind() == AkActivate && sc.s.objs[Obj(a.Source())].card == id["Arena of Glory"]
		})
		DebugPayTriggersEarly = false
		if !ok {
			t.Errorf("the exert is not offered (triggers early: %v)", early)
		}
	}
}
