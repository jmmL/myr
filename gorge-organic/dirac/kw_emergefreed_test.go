package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestEmergeFreedCreature: Twisted Riddlekeeper's emerge {5}{C}{U} with a
// Nyxborn Hydra bestowed on an Eldrazi Spawn. The Spawn is sacrificed for {C}
// before the cast, and the Hydra, a creature again (CR 702.103f), is the
// creature to sacrifice (CR 605.3a, 702.119a).
func TestEmergeFreedCreature(t *testing.T) {
	islands := func(n int, board ...string) []string {
		for range n {
			board = append(board, "Island")
		}
		return board
	}
	for _, tc := range []struct {
		name  string
		board []string
		want  bool
	}{
		{"the Hydra's mana value makes up the last mana", islands(5, offerSpawn, "Nyxborn Hydra"), true},
		{"one land short", islands(4, offerSpawn, "Nyxborn Hydra"), false},
		{"the Spawn taps first", islands(4, offerSpawn, "Nyxborn Hydra", ccPath), true},
		{"one land short though the Spawn taps", islands(3, offerSpawn, "Nyxborn Hydra", ccPath), false},
		{"Phyrexian Tower takes the Hydra", islands(2, offerSpawn, "Nyxborn Hydra", "Phyrexian Tower", "Basking Broodscale"), true},
		{"one land short though the Tower takes the Hydra", islands(1, offerSpawn, "Nyxborn Hydra", "Phyrexian Tower", "Basking Broodscale"), false},
		{"two Spawns wear one each", islands(2, offerSpawn, "Nyxborn Hydra", offerSpawn, "Nyxborn Unicorn", "Phyrexian Tower"), true},
		{"its trigger resolves first", islands(5, offerSpawn, "Nyxborn Hydra", "Idol of False Gods"), true},
	} {
		for i, cfg := range []Config{PlayAllConfig(), PlayConfig(), {GorgeLowering: true}} {
			sc, _, o := aeScen(t, cfg, tc.board, "hand", "Twisted Riddlekeeper")
			s := sc.s
			spawn := NoSlot
			var host, worn Obj // the last pair, whose creature is the one sacrificed
			var order [MaxPerm]Slot
			for _, sl := range order[:s.battlefieldOrder(0, s.ctrlM[0], order[:], 0)] {
				switch s.k().t.Cards[s.cardAt(sl)].Name {
				case offerSpawn:
					spawn = sl
				case "Nyxborn Hydra", "Nyxborn Unicorn":
					host, worn = s.perms[spawn].obj, s.perms[sl].obj
					s.perms[sl].attached = spawn
					s.touchSl(sl)
					s.touchSl(spawn)
				}
			}
			s.refreshTy(s.k())
			if s.isCreature(s.k(), s.objs[worn].slot) {
				t.Fatal("the bestowed permanent is a creature")
			}
			var d Decision
			offeredAction(s, &d, func(a Action) bool { return a.Kind() == AkMayFlash && a.Source() == TCode(o) })
			got := false
			for _, a := range d.Options[:d.N] {
				if a.Kind() != AkMayFlash || a.Source() != TCode(o) {
					continue
				}
				got = true
				if _, _, bad := xAnswers(s, a, 1); bad != "" {
					t.Errorf("%s (config %d): %s", tc.name, i, bad)
				}
				w := new(State)
				w.CopyFrom(s)
				w.Apply(a)
				for m := w.ctrlM[0]; m.any(); m = m.rest() {
					// a sorcery-speed cast waits for the stack to be empty (CR 307.1): the Idol already has its counter
					if sl := m.first(); w.k().t.Cards[w.cardAt(sl)].Name == "Idol of False Gods" && w.perms[sl].p1 != 1 {
						t.Errorf("%s (config %d): the Riddlekeeper is cast with %d counters on the Idol, want 1", tc.name, i, w.perms[sl].p1)
					}
				}
				for range 20 {
					var e Decision
					if w.StepInto(&e); e.Kind == DkPriority || e.Kind == DkNone {
						break
					}
					w.Apply(e.Options[0])
				}
				if w.objs[o].zone != kop.ZoneStack || w.objs[host].zone == kop.ZoneBattlefield || w.objs[worn].zone == kop.ZoneBattlefield {
					t.Errorf("%s (config %d): the Riddlekeeper is in zone %d, the Spawn in %d, the Hydra in %d", tc.name, i, w.objs[o].zone, w.objs[host].zone, w.objs[worn].zone)
				}
			}
			if got != tc.want {
				t.Errorf("%s (config %d): offered %v, want %v", tc.name, i, got, tc.want)
			}
		}
	}
}

// TestEmergeSacrificesFreedAura: Herigast (emerge {6}{R}{R}) with an Eldrazi Spawn that
// Springheart Nantuko is bestowed on, and no other creature. Sacrificed for {C}, the
// Spawn leaves the Nantuko a creature (CR 702.103f) of mana value 2, and with it as the
// emerge sacrifice the cost is {4}{R}{R}: five lands and that {C}.
func TestEmergeSacrificesFreedAura(t *testing.T) {
	const herigast, nantuko = "Herigast, Erupting Nullkite", "Springheart Nantuko"
	for _, tc := range []struct {
		name  string
		lands int
		aura  bool // the Nantuko enchants the Spawn, else it is a creature beside it
		off   bool // the mutation switch
		want  bool
	}{
		{"six lands", 6, true, false, true},
		{"five lands", 5, true, false, true},
		{"four lands", 4, true, false, false},
		{"six lands, Auras left out", 6, true, true, false},
		{"five lands, no Aura", 5, false, false, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if notSolver(PlayAllConfig(), tc.off) {
				t.Skip()
			}
			DebugNoEmergeFreed = tc.off
			defer func() { DebugNoEmergeFreed = false }()
			cfg := PlayAllConfig()
			cfg.NoElide = true
			board := []string{offerSpawn, nantuko}
			for range tc.lands {
				board = append(board, "Mountain")
			}
			sc, id := offerScen(t, cfg, board, []string{herigast}, nil)
			s := sc.s
			var spawn, aura Slot
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				switch s.cardAt(m.first()) {
				case id[offerSpawn]:
					spawn = m.first()
				case id[nantuko]:
					aura = m.first()
				}
			}
			if tc.aura {
				s.attachTo(s.k(), aura, spawn)
				s.refreshTy(s.k())
				if s.isCreature(s.k(), aura) {
					t.Fatal("the bestowed Nantuko is still a creature")
				}
			}
			o := s.perms[aura].obj
			var d Decision
			act, got := offeredAction(s, &d, func(a Action) bool { return a.Kind() == AkMayFlash })
			if got != tc.want {
				t.Fatalf("emerge offered %v, want %v", got, tc.want)
			}
			if !got {
				return
			}
			if !finishPlay(s, act) {
				t.Fatal("the emerge cast was taken back")
			}
			if s.objs[o].slot != NoSlot {
				t.Error("the Nantuko was not the emerge sacrifice")
			}
		})
	}
}
