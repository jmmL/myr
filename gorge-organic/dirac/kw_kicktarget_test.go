package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestKickedCastTargetBeforeMana: a kicked spell's target is chosen before its mana is made (CR 601.2c, 601.2g), so an Eldrazi Spawn
// that must tap and be sacrificed for the cost can be the target. Expel the Unworthy kicked costs {3}{W}{W}.
func TestKickedCastTargetBeforeMana(t *testing.T) {
	defer func() { DebugKickedTapsFirst = false }()
	path := "Path of Annihilation" // Eldrazi tap for mana
	for _, tc := range []struct {
		name         string
		board        []string
		play         Config
		targets      int // the targets asked for
		old          int // and with the mana made first; -1: the cast can't be completed and isn't offered
		spawnsLeft   int
		lands, spell int
	}{
		{"the Spawn is the only creature", []string{"Plains", "Plains", "Plains", path, offerSpawn}, PlayAllConfig(), 1, -1, 0, 3, 1},
		{"the same on the plain menu", []string{"Plains", "Plains", "Plains", path, offerSpawn}, PlayConfig(), 1, -1, 0, 3, 1},
		{"beside another creature", []string{"Plains", "Plains", "Plains", "Plains", offerSpawn, "Savannah Lions"}, PlayAllConfig(), 2, 1, 0, 4, 1},
		{"lands alone pay", []string{"Plains", "Plains", "Plains", "Plains", "Plains", offerSpawn}, PlayAllConfig(), 1, 1, 1, 5, 1},
	} {
		for _, old := range []bool{false, true} {
			cfg := tc.play
			if notSolver(cfg, old) {
				continue
			}
			DebugKickedTapsFirst = old
			cfg.NoElide = true
			sc, id := offerScen(t, cfg, tc.board, []string{"Expel the Unworthy"}, nil)
			s := sc.s
			var d Decision
			s.StepInto(&d)
			i := 0
			for i < int(d.N) && !(d.Options[i].Kind() == AkCast && d.Options[i].Mode() == 1) {
				i++
			}
			if offered := i < int(d.N); offered != (!old || tc.old > 0) {
				t.Errorf("%s, mana first %v: the kicked cast is offered: %v", tc.name, old, offered)
				continue
			} else if !offered {
				continue
			}
			undos := s.undos
			s.Apply(d.Options[i])
			s.StepInto(&d)
			asked, spawn := -1, -1
			if d.Kind == DkTarget {
				asked = int(d.N)
				for j, a := range d.Options[:d.N] {
					if s.objs[Obj(a.Target())].card == id[offerSpawn] {
						spawn = j
					}
				}
			}
			want := tc.targets
			if old {
				want = tc.old
			}
			if asked != want {
				t.Errorf("%s, mana first %v: %d targets asked for, want %d", tc.name, old, asked, want)
			}
			if old {
				continue
			}
			if spawn < 0 {
				t.Errorf("%s: the Spawn can't be the target", tc.name)
				continue
			}
			s.Apply(d.Options[spawn])
			s.StepInto(&d)
			spawns, tapped := 0, 0
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				switch sl := m.first(); {
				case s.cardAt(sl) == id[offerSpawn]:
					spawns++
				case s.perms[sl].flags&pfTapped != 0:
					tapped++
				}
			}
			if s.undos != undos || int(s.sp) != tc.spell || spawns != tc.spawnsLeft || tapped != tc.lands || s.pl[0].pool != ([6]uint8{}) {
				t.Errorf("%s: %d taken back, %d on the stack, %d Spawns left, %d lands tapped, pool %v", tc.name, s.undos-undos, s.sp, spawns, tapped, s.pl[0].pool)
			}
		}
	}
}

// TestKickedCastFromExileKeepsTheSpawn: a kicked cast from exile taps the Eldrazi Spawns that can tap, as a cast with the mana made
// first does: only a cast that would lose its last target that way waits for it, for the later payment may sacrifice them.
func TestKickedCastFromExileKeepsTheSpawn(t *testing.T) {
	path := "Path of Annihilation" // Eldrazi tap for mana
	for _, tc := range []struct {
		card   string
		board  []string
		theirs bool // the opponent has a creature
		gone   int
	}{
		{"Expel the Unworthy", []string{"Plains", "Plains", "Plains", path, "Plains", offerSpawn}, true, 0},
		{"Divine Resilience", []string{path, offerTreasure, "Plains", "Plains", offerSpawn}, true, 1},
		{"Divine Resilience", []string{path, offerTreasure, "Plains", offerSpawn, offerSpawn}, true, 1},
		{"Expel the Unworthy", []string{"Plains", "Plains", "Plains", path, offerSpawn}, false, 1}, // the Spawn, its only target
	} {
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, tc.board, []string{tc.card}, nil)
		s := sc.s
		if tc.theirs {
			sc.perm(id["Spawn-Gang Commander"], 1)
		}
		o := sc.obj(id[tc.card], 0)
		s.place(o, kop.ZoneExile, false)
		*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0, turn: mayWord(s.turn)}
		s.g.nmay++
		var d Decision
		a, ok := offeredAction(s, &d, func(a Action) bool { return a.Kind() == AkCast && Obj(a.Source()) == o && a.Mode()&1 != 0 })
		if !ok {
			t.Errorf("%s, %v: the kicked cast is not offered", tc.card, tc.board)
			continue
		}
		n, asked := s.ctrlM[0].count(), false
		s.Apply(a)
		for s.StepInto(&d); d.Kind == DkTarget; s.StepInto(&d) {
			asked = true
			s.Apply(d.Options[0])
		}
		for ; d.Kind == DkChoose && d.Sub == ChCostSacrifice; s.StepInto(&d) { // the solver asks which goes
			s.Apply(sparing(s, &d))
		}
		if gone := n - s.ctrlM[0].count(); d.Kind != DkPriority || s.sp != 1 || !asked || gone != tc.gone {
			t.Errorf("%s, %v: question %v, %d on the stack, target asked %v, %d permanents gone, want %d", tc.card, tc.board, d.Kind, s.sp, asked, gone, tc.gone)
		}
	}
}
