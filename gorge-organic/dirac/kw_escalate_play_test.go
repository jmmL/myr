package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// castModes casts Collective Resistance and chooses modes in order, then the
// first target each time. offered is false when one of them is not on offer;
// more is the modes on offer once all are chosen; taps is what the finished
// cast tapped or sacrificed, -1 when it was taken back.
func castModes(t *testing.T, sc *scen, card CardID, modes []uint8) (offered bool, more, taps int) {
	t.Helper()
	s := sc.s
	idle := func() (n int) {
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			if s.perms[m.first()].flags&pfTapped == 0 {
				n++
			}
		}
		return n
	}
	a, ok := playAt(s, card, AkCast)
	if !ok {
		t.Fatal("Collective Resistance is not offered")
	}
	before, undos := idle(), s.undos
	var d Decision
	for s.Apply(a); ; s.Apply(a) {
		s.StepInto(&d)
		if d.Kind == DkNone || d.Kind == DkPriority {
			break
		}
		a = d.Options[0]
		if d.Kind != DkModes {
			continue
		}
		ok = false
		for _, o := range d.Options[:d.N] {
			switch {
			case len(modes) == 0 && o.Kind() == AkDone, len(modes) > 0 && o.Kind() == AkMode && o.Mode() == modes[0]:
				a, ok = o, true
			case len(modes) == 0:
				more++
			}
		}
		if !ok {
			return false, more, 0
		}
		if len(modes) > 0 {
			modes = modes[1:]
		}
	}
	if len(modes) > 0 {
		return false, more, 0
	}
	if s.undos != undos {
		return true, more, -1
	}
	return true, more, before - idle()
}

// TestEscalateFromUntappedSources: the modes are chosen before any mana is made
// (CR 601.2b, 601.2f-h), so Collective Resistance ({1}{G}, escalate {G}) has as
// many modes as the untapped sources pay for (CR 702.120a), on both menus that
// games are played on.
func TestEscalateFromUntappedSources(t *testing.T) {
	const artifact, enchantment, creature = 0, 1, 2
	things := []string{"Goldvein Pick", "Path of Annihilation"}
	with := func(n ...string) []string { return append(n, things...) }
	for _, tc := range []struct {
		name    string
		board   []string
		hand    []string
		energy  uint8
		modes   []uint8
		offered bool
		more    int
		taps    int
	}{
		{"four Forests, one mode", with("Forest", "Forest", "Forest", "Forest"), nil, 0, []uint8{artifact}, true, 1, 2},
		{"four Forests, two modes", with("Forest", "Forest", "Forest", "Forest"), nil, 0, []uint8{artifact, enchantment}, true, 0, 3},
		{"four Forests, two modes, other order", with("Forest", "Forest", "Forest", "Forest"), nil, 0, []uint8{enchantment, artifact}, true, 0, 3},
		{"four Forests, three modes", with("Forest", "Forest", "Forest", "Forest", "Savannah Lions"), nil, 0, []uint8{artifact, enchantment, creature}, true, 0, 4},
		{"three Forests, three modes", with("Forest", "Forest", "Forest", "Savannah Lions"), nil, 0, []uint8{artifact, enchantment, creature}, false, 0, 0},
		{"three Forests, two of three modes", with("Forest", "Forest", "Forest", "Savannah Lions"), nil, 0, []uint8{artifact, creature}, true, 0, 3},
		{"two Forests", with("Forest", "Forest"), nil, 0, []uint8{artifact, enchantment}, false, 0, 0},
		{"two Forests, one mode", with("Forest", "Forest"), nil, 0, []uint8{enchantment}, true, 0, 2},
		{"one green source", with("Forest", "Mountain", "Mountain"), nil, 0, []uint8{artifact, enchantment}, false, 0, 0},
		{"the Mountain pays {1} though the hand has a red card", with("Forest", "Llanowar Elves", "Mountain"), []string{"Burst Lightning"}, 0, []uint8{artifact, enchantment}, true, 0, 3},
		{"the hand's red card keeps the Mountain", with("Forest", "Forest", "Forest", "Mountain"), []string{"Burst Lightning"}, 0, []uint8{artifact, enchantment}, true, 0, 3},
		// Path of Annihilation lets an Eldrazi Spawn tap for any colour: no mana is made before the modes are chosen
		{"two Spawns and a Mountain", with(offerSpawn, offerSpawn, "Mountain"), nil, 0, []uint8{artifact, enchantment}, true, 0, 3},
		{"three Spawns, two modes", with(offerSpawn, offerSpawn, offerSpawn), nil, 0, []uint8{artifact, enchantment}, true, 1, 3},
		// Solar Transformer's second ability makes a colour for one energy
		{"Solar Transformer with energy", with("Forest", "Mountain", "Solar Transformer"), nil, 1, []uint8{artifact, enchantment}, true, 0, 3},
		{"Solar Transformer without energy", with("Forest", "Mountain", "Solar Transformer"), nil, 0, []uint8{artifact, enchantment}, false, 0, 0},
	} {
		for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
			cfg.KeepHand, cfg.NoElide = 1, true
			sc, id := offerScen(t, cfg, tc.board, append([]string{"Collective Resistance"}, tc.hand...), nil)
			sc.s.g.energy[0] = tc.energy
			for m := sc.s.ctrlM[0]; m.any(); m = m.rest() {
				sc.s.perms[m.first()].flags &^= pfTapped // (Solar Transformer enters tapped)
			}
			offered, more, taps := castModes(t, sc, id["Collective Resistance"], tc.modes)
			if offered != tc.offered || offered && (more != tc.more || taps != tc.taps) {
				t.Errorf("%s (offerAll %d): offered %v, then %d more, %d tapped; want %v, %d, %d", tc.name, cfg.OfferAll, offered, more, taps, tc.offered, tc.more, tc.taps)
			}
		}
	}
}

// TestEscalateClampKeptForTheLockstep: gorge clamps the modes to the floating
// mana, so the menu compared with it still does, and so does the mutation switch.
func TestEscalateClampKeptForTheLockstep(t *testing.T) {
	board := []string{"Forest", "Forest", "Forest", "Forest", "Goldvein Pick", "Path of Annihilation"}
	for _, off := range []bool{false, true} {
		cfg := LockstepConfig(SurfaceFull)
		if off {
			if DebugSolver {
				break // the switch is for the menu the solver replaces
			}
			cfg = PlayAllConfig()
		}
		DebugEscalatePoolOnly = off
		sc, id := offerScen(t, cfg, board, []string{"Collective Resistance"}, nil)
		offered, _, _ := castModes(t, sc, id["Collective Resistance"], []uint8{0, 1})
		DebugEscalatePoolOnly = false
		if offered {
			t.Errorf("switch %v: two modes offered with only {1}{G} floating", off)
		}
	}
}

// TestEscalateConvokeDeclined: Party Thrasher gives a spell cast from exile
// convoke. Once two modes are chosen that need the tap, the question about it
// has no answer that takes the cast back, on either menu.
func TestEscalateConvokeDeclined(t *testing.T) {
	for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, []string{"Savannah Lions", "Forest", "Forest", "Goldvein Pick", "Party Thrasher"}, []string{"Collective Resistance"}, nil)
		s := sc.s
		o := sc.obj(id["Collective Resistance"], 0)
		s.place(o, kop.ZoneExile, false)
		*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0, turn: mayWord(s.turn)}
		s.g.nmay++
		var walk func(s *State, a Action, depth int)
		lines, two := 0, 0
		walk = func(s *State, a Action, depth int) {
			w := new(State)
			w.CopyFrom(s)
			w.Apply(a)
			var d Decision
			w.StepInto(&d)
			if d.Kind == DkNone || d.Kind == DkPriority {
				lines++
				if w.undos != s.undos {
					t.Errorf("offerAll %d: a line of the cast was taken back", cfg.OfferAll)
				} else if w.stack[0].mode&3 == 3 || w.stack[0].mode&5 == 5 { // two modes
					two++
				}
				return
			}
			for _, o := range d.Options[:d.N] {
				walk(w, o, depth+1)
			}
		}
		var d Decision
		s.StepInto(&d)
		var a Action
		ok := false
		for _, b := range d.Options[:d.N] {
			if b.Kind() == AkCast && Obj(b.Source()) == o {
				a, ok = b, true
			}
		}
		if !ok {
			t.Fatal("Collective Resistance is not offered from exile")
		}
		walk(s, a, 0)
		if two == 0 {
			t.Errorf("offerAll %d: no line of %d has two modes", cfg.OfferAll, lines)
		}
	}
}
