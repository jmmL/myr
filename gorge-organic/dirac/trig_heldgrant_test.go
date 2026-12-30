package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestSacrificedGrantTriggers: a creature becomes the target of a spell before the
// mana for it is made (CR 601.2c, 601.2g), so it triggers with the ability Nadu,
// Winged Wisdom gave it although Nadu is then sacrificed to Phyrexian Tower. The
// game goes on from a copy at every decision, as the bots' search plays it.
func TestSacrificedGrantTriggers(t *testing.T) {
	const nadu, tower, bears, spell = "Nadu, Winged Wisdom", "Phyrexian Tower", "Skittering Precursor", "Breathe Your Last"
	for _, c := range []struct {
		name        string
		sac, target string
		mine        bool // the target is the caster's
		prep        func(s *State, sl map[string]Slot, id map[string]CardID)
		want        int // Nadu's triggers
	}{
		{"Nadu for another creature", nadu, bears, true, nil, 1},
		{"another creature for Nadu", bears, nadu, true, nil, 1},
		{"Nadu for the opponent's creature", nadu, "Eldrazi Repurposer", false, nil, 0},
		{"Nadu without abilities", nadu, bears, true, func(s *State, sl map[string]Slot, _ map[string]CardID) {
			s.perms[sl[nadu]].ovr.flags |= ovLoseAll
		}, 0},
		{"triggered twice this turn", nadu, bears, true, func(s *State, sl map[string]Slot, id map[string]CardID) {
			k := s.k()
			o := s.perms[sl[bears]].obj
			cd := &k.t.Cards[id[nadu]]
			for i := range cd.Abilities {
				if a := &cd.Abilities[i]; a.Kind == kop.AbTriggered && isBecomesTarget(a) {
					l := trigListener{obj: o, sl: sl[bears], ctrl: 0, card: id[nadu], ab: uint8(i), host: s.perms[sl[nadu]].obj + 1}
					s.markTrigTurn(l, a)
					s.markTrigTurn(l, a)
				}
			}
		}, 0},
	} {
		for _, off := range []bool{false, true} { // off: the mutation
			cfg := PlayAllConfig() // as bots play: which creature is sacrificed is asked
			cfg.NoElide = true
			if notSolver(cfg, off) {
				continue
			}
			sc, id := offerScen(t, cfg, []string{"Swamp", tower, bears, nadu}, []string{spell}, []string{"Eldrazi Repurposer"})
			sc.perm(id["Eldrazi Repurposer"], 1)
			sl := map[string]Slot{}
			for m := sc.s.occ; m.any(); m = m.rest() {
				sl[sc.k.t.Cards[sc.s.cardAt(m.first())].Name] = m.first()
			}
			if c.prep != nil {
				c.prep(sc.s, sl, id)
			}
			DebugNoHeldGrants = off
			s, sacked, aimed := sc.s, false, false
			var d Decision
			s.StepInto(&d)
			pick := func(f func(a Action) bool) {
				for _, a := range d.Options[:d.N] {
					if f(a) {
						w := new(State)
						w.CopyFrom(s)
						clear(s.cold.buf) // the copy must not read the original
						s = w
						s.Apply(a)
						s.StepInto(&d)
						return
					}
				}
				t.Fatalf("%s: no such option in %v", c.name, d.Options[:d.N])
			}
			at := func(name string) func(a Action) bool {
				return func(a Action) bool { return Obj(a.Source()) == s.perms[sl[name]].obj }
			}
			targ := func(name string) func(a Action) bool {
				return func(a Action) bool { return TCode(a.Target()) == TCode(s.perms[sl[name]].obj) }
			}
			pick(func(a Action) bool { return a.Kind() == AkCast })
			for i := 0; i < 8 && d.Kind != DkPriority; i++ {
				if d.Options[0].Kind() == AkOrder { // Precursor's own trigger beside Nadu's
					pick(func(Action) bool { return true })
				} else if d.Options[0].Kind() == AkTarget {
					pick(targ(c.target))
					aimed = true
				} else {
					pick(at(c.sac))
					sacked = true
				}
			}
			DebugNoHeldGrants = false
			if !sacked || !aimed || s.occ.has(sl[c.sac]) {
				t.Fatalf("%s: not played as meant (sacrificed %v, aimed %v)", c.name, sacked, aimed)
			}
			n := 0
			for _, e := range s.stack[:s.sp] {
				if e.kind == seTrigger && e.card == id[nadu] {
					n++
				}
			}
			want := c.want
			if off && c.sac == nadu {
				want = 0
			}
			if n != want || s.stack[0].kind != seSpell {
				t.Errorf("%s (off %v): %d of Nadu's triggers over the spell, want %d", c.name, off, n, want)
			}
			if r := s.sacRec(); r.nheld != 0 {
				t.Errorf("%s: %d grants still noted at the next priority", c.name, r.nheld)
			}
		}
	}
}
