package dirac

import "testing"

// TestOnlyTargetTapsForAGrantedColour: under Path of Annihilation Snapping Voidcraw has
// "{T}: Add one mana of any color" beside its own "{T}: Add {C}{C}". Tapped for the coloured
// half of a hybrid cost it is still there to be the spell's only target (CR 601.2c, 601.2g).
// One tap makes the {C}{C} or the colour, never both and never two coloured mana.
func TestOnlyTargetTapsForAGrantedColour(t *testing.T) {
	const (
		stomp, harvest  = "Stump Stomp", "Strength of the Harvest"
		repast, voidcrw = "Revitalizing Repast", "Snapping Voidcraw"
		tower           = "Phyrexian Tower"
	)
	for _, tc := range []struct {
		name  string
		board []string
		spell string
		sick  bool
		off   bool
		want  bool
	}{
		{"Stump Stomp", []string{"Island", ccPath, voidcrw}, stomp, false, false, true},
		{"mutation", []string{"Island", ccPath, voidcrw}, stomp, false, true, false},
		{"Strength of the Harvest", []string{"Island", "Island", ccPath, voidcrw}, harvest, false, false, true},
		{"Revitalizing Repast", []string{ccPath, voidcrw}, repast, false, false, true},
		{"Legion Leadership", []string{"Island", ccPath, voidcrw}, "Legion Leadership", false, false, true},
		{"Glasswing Grace", []string{"Island", "Island", "Plains", "Island", ccPath, voidcrw}, "Glasswing Grace", false, false, true},
		{"Glasswing Grace, one coloured mana for two", []string{"Island", "Island", "Island", "Island", ccPath, voidcrw}, "Glasswing Grace", false, false, false},
		{"the land makes the colour", []string{"Mountain", ccPath, voidcrw}, stomp, false, false, true},
		{"one land short: {C}{C} and the colour are one tap", []string{"Island", ccPath, voidcrw}, harvest, false, false, false},
		{"the land makes the colour, Voidcraw its own {C}{C}", []string{"Plains", ccPath, voidcrw}, harvest, false, false, true},
		{"no other land: one coloured mana, not two", []string{ccPath, voidcrw}, stomp, false, false, false},
		{"no Path", []string{"Island", voidcrw}, stomp, false, false, false},
		{"Voidcraw came this turn", []string{"Island", ccPath, voidcrw}, stomp, true, false, false},
		{"only Phyrexian Tower taking the target would pay", []string{tower, ccPath, voidcrw}, harvest, false, false, false},
		{"Phyrexian Tower taps for {C}", []string{tower, ccPath, voidcrw}, stomp, false, false, true},
	} {
		for _, cfg := range []Config{LockstepConfig(SurfaceFull), PlayConfig(), PlayAllConfig()} {
			cfg.NoElide = true
			if notSolver(cfg, tc.off || tc.board[0] == tower && !tc.want) { // (it offers the cast that sacrifices its own target)
				continue
			}
			sc, id := offerScen(t, cfg, tc.board, []string{tc.spell}, nil)
			s := sc.s
			target := s.slotOfCard(id[voidcrw])
			if tc.sick {
				s.perms[target].flags |= pfSick
			}
			if tc.spell == stomp {
				sc.perm(id[voidcrw], 1) // something for it to hit
			}
			DebugKeptGrantUnread, DebugPlainTargetKept = tc.off, tc.off // (the bots' menu would try the cast all the same)
			var d Decision
			a, ok := offeredAction(s, &d, func(a Action) bool {
				return a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id[tc.spell]
			})
			if ok != tc.want {
				t.Errorf("%s (every play offered: %v): offered %v, want %v", tc.name, cfg.OfferAll, ok, tc.want)
			}
			if ok && tc.want && cfg.OfferAll != 0 {
				s.Apply(a)
				s.StepInto(&d)
				for i := 0; i < 40 && d.Kind != DkPriority && d.Kind != DkNone; i++ {
					s.Apply(d.Options[0])
					s.StepInto(&d)
				}
				if s.sp != 1 || s.stack[0].card != id[tc.spell] || !s.ctrlM[0].has(target) {
					t.Errorf("%s: not cast with Voidcraw still there (stack %d, there %v)", tc.name, s.sp, s.ctrlM[0].has(target))
				}
			}
			DebugKeptGrantUnread, DebugPlainTargetKept = false, false
		}
	}
}
