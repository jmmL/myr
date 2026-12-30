package dirac

import "testing"

// TestFilterDoesNotKeepTarget: the one Eldrazi Spawn that must pay for Strength of the
// Harvest is no target for it, and Arena of Glory's {R}, {T}: Add {R}{R} makes no third mana
// beside a land for red or green. With one more land the lands pay and the Spawn is a target.
func TestFilterDoesNotKeepTarget(t *testing.T) {
	DebugPlainTargetKept = true  // (the bots' menu also lists the cast on the Spawn that then pays: TestOnlyTargetOfAnAuraPays)
	DebugKeepNeutralFilts = true // (the bots' search leaves the exert out, so it can't be miscounted there)
	defer func() { DebugPlainTargetKept, DebugKeepNeutralFilts = false, false }()
	const aura = "Strength of the Harvest"
	for _, tc := range []struct {
		name  string
		board []string
		free  bool
		want  int
	}{
		{"spawn must pay", []string{"Arena of Glory", "Rugged Highlands", offerSpawn}, false, 0},
		{"mutation", []string{"Arena of Glory", "Rugged Highlands", offerSpawn}, true, 1},
		{"no red for the filter", []string{"Arena of Glory", "Forest", offerSpawn}, false, 0},
		{"lands pay", []string{"Mountain", "Arena of Glory", "Forest", offerSpawn}, false, 1},
	} {
		for _, cfg := range []Config{LockstepConfig(SurfaceFull), PlayAllConfig()} {
			if notSolver(cfg, tc.want == 0 || tc.free) { // (it offers the cast that sacrifices its own target)
				continue
			}
			sc, id := offerScen(t, cfg, tc.board, []string{aura}, nil)
			for m := sc.s.occ; m.any(); m = m.rest() {
				sc.s.perms[m.first()].flags &^= pfTapped // (Arena of Glory enters tapped)
			}
			DebugKeepsFiltersFree = tc.free
			var d Decision
			sc.s.StepInto(&d)
			DebugKeepsFiltersFree = false
			n := 0
			for _, a := range d.Options[:d.N] {
				if a.Kind() == AkCast && sc.s.objs[a.Source()].card == id[aura] {
					n++
				}
			}
			if n != tc.want {
				t.Errorf("%s (every play offered: %v): %d casts of the Aura, want %d", tc.name, cfg.OfferAll, n, tc.want)
			}
		}
	}
}
