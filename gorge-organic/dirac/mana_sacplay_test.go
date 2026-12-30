package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// sacPlayCfg is the bots' menu with these plays on for both seats.
func sacPlayCfg(solver uint8) Config {
	cfg := PlayAllConfig()
	cfg.PlanFees, cfg.Solver, cfg.SacMana, cfg.SacTreasure, cfg.NoElide = true, solver, 3, 0, true
	return cfg
}

// sacPlays is the objects that the priority menu offers to sacrifice for mana.
func sacPlays(t *testing.T, s *State) (out []Obj) {
	t.Helper()
	var d Decision
	s.StepInto(&d)
	if d.Kind != DkPriority {
		t.Fatalf("not at priority: kind %d", d.Kind)
	}
	for _, a := range d.Options[:d.N] {
		if s.sacPlayAct(s.k(), a) {
			out = append(out, Obj(a.Source()))
		}
	}
	return
}

// boardObjs is the battlefield objects of card c, in order.
func boardObjs(s *State, c CardID) (out []Obj) {
	for i := range s.NumObjs() {
		if o := Obj(i); s.objs[o].slot != NoSlot && s.objs[o].card == c {
			out = append(out, o)
		}
	}
	return
}

func eachSolver(t *testing.T, f func(t *testing.T, solver uint8)) {
	t.Run("old", func(t *testing.T) { f(t, 0) })
	t.Run("solver", func(t *testing.T) { f(t, 3) })
}

// Writhing Chrysalis: "Whenever you sacrifice another Eldrazi, put a +1/+1 counter on Writhing Chrysalis."
func TestSacPlayForCounter(t *testing.T) {
	eachSolver(t, func(t *testing.T, solver uint8) {
		sc, id := offerScen(t, sacPlayCfg(solver), []string{"Writhing Chrysalis", offerSpawn}, nil, nil)
		s := sc.s
		sp, ch := boardObjs(s, id[offerSpawn])[0], boardObjs(s, id["Writhing Chrysalis"])[0]
		s.active = 1 // at instant speed, in the other player's turn
		if got := sacPlays(t, s); len(got) != 1 || got[0] != sp {
			t.Fatalf("offered %v, want the Spawn %d", got, sp)
		}
		sc.do(t, AkActivate, TCode(sp), scAny)
		if s.objs[sp].slot != NoSlot || s.pl[0].pool[kop.C] != 1 {
			t.Fatalf("Spawn on the battlefield: %v, {C} floating: %d", s.objs[sp].slot != NoSlot, s.pl[0].pool[kop.C])
		}
		d := s.Step()
		if s.sp != 1 {
			t.Fatalf("%d on the stack, want the trigger", s.sp)
		}
		for i := 0; s.sp > 0 && i < 4; i++ {
			d = s.Step()
			if d.Kind != DkPriority {
				t.Fatalf("decision kind %d", d.Kind)
			}
			s.Apply(MakeAction(AkPass, 0, 0, 0))
		}
		if n := s.perms[sc.slot(ch)].p1; n != 1 {
			t.Fatalf("%d counters on Writhing Chrysalis, want 1", n)
		}
	})
}

// First example: a lifelinker blocked by a Spawn that is then sacrificed stays blocked (CR 509.1h), deals no damage
// (CR 510.1c) and gains its controller nothing.
func TestSacPlayBlockerAgainstLifelink(t *testing.T) {
	eachSolver(t, func(t *testing.T, solver uint8) {
		for _, sac := range []bool{false, true} {
			sc, id := offerScen(t, sacPlayCfg(solver), []string{"Writhing Chrysalis"}, nil, nil)
			s := sc.s
			at := boardObjs(s, id["Writhing Chrysalis"])[0]
			s.perms[sc.slot(at)].eotKw |= kop.KwLifelink
			sp := sc.perm(id[offerSpawn], 1)
			s.objs[sp].of |= ofToken
			power, _ := s.pt(s.k(), sc.slot(at))
			sc.passUntil(t, kop.StepAttackers)
			sc.do(t, AkAttack, TCode(at), scAny)
			sc.do(t, AkDone, scAny, scAny)
			sc.passUntil(t, kop.StepBlockers)
			sc.do(t, AkBlock, TCode(sp), TCode(at))
			sc.do(t, AkDone, scAny, scAny)
			if d := s.Step(); d.Player != 0 || len(sacPlays(t, s)) != 0 {
				t.Fatalf("player %d has priority with the other's Spawn on the menu", d.Player)
			}
			sc.do(t, AkPass, scAny, scAny)
			if sac {
				sc.do(t, AkActivate, TCode(sp), scAny)
				if d := s.Step(); d.Player != 1 {
					t.Fatal("the player lost priority")
				}
			}
			sc.finishCombat(t)
			want := int16(20)
			if !sac {
				want += int16(power)
			}
			if got := int16(s.pl[0].life); got != want {
				t.Errorf("sacrificed %v: the attacker's controller has %d life, want %d", sac, got, want)
			}
			if s.pl[1].life != 20 {
				t.Errorf("sacrificed %v: the defender has %d life, want 20", sac, s.pl[1].life)
			}
		}
	})
}

// Second example: a {1}{G} creature from Forest, Island and two Spawns. The payment taps both lands and asks nothing, with the
// solver too; with a Spawn sacrificed first its mana pays {1} and the Island stays untapped.
func TestSacPlayKeepsColouredLand(t *testing.T) {
	eachSolver(t, func(t *testing.T, solver uint8) {
		for _, sac := range []bool{false, true} {
			sc, id := offerScen(t, sacPlayCfg(solver), []string{"Forest", "Island", offerSpawn, offerSpawn}, []string{"Fanatic of Rhonas"}, nil)
			s := sc.s
			if sac {
				if got := sacPlays(t, s); len(got) != 1 {
					t.Fatalf("offered %v, want one of two like Spawns", got)
				}
				sc.do(t, AkActivate, scAny, scAny)
			}
			sc.do(t, AkCast, scAny, scAny)
			if d := s.Step(); d.Kind != DkPriority || s.sp != 1 {
				t.Fatalf("decision kind %d with %d on the stack, want the creature cast unasked", d.Kind, s.sp)
			}
			island, forest := boardObjs(s, id["Island"])[0], boardObjs(s, id["Forest"])[0]
			if s.Tapped(island) == sac || !s.Tapped(forest) {
				t.Errorf("sacrificed first %v: Island tapped %v, Forest tapped %v", sac, s.Tapped(island), s.Tapped(forest))
			}
			want := 2
			if sac {
				want = 1
			}
			if n := len(boardObjs(s, id[offerSpawn])); n != want {
				t.Errorf("sacrificed first %v: %d Spawns left, want %d", sac, n, want)
			}
		}
	})
}

// One of several Spawns that nothing tells apart is offered; each that differs is offered too.
func TestSacPlayAlikeOnce(t *testing.T) {
	for _, c := range []struct {
		name string
		do   func(sc *scen, id map[string]CardID, x Obj)
		want int
	}{
		{"alike", func(*scen, map[string]CardID, Obj) {}, 1},
		{"tapped", func(sc *scen, _ map[string]CardID, x Obj) { sc.s.perms[sc.slot(x)].flags |= pfTapped }, 2},
		{"sick", func(sc *scen, _ map[string]CardID, x Obj) { sc.s.perms[sc.slot(x)].flags |= pfSick }, 2},
		{"counter", func(sc *scen, _ map[string]CardID, x Obj) { sc.s.perms[sc.slot(x)].p1 = 1 }, 2},
		{"damage", func(sc *scen, _ map[string]CardID, x Obj) {
			sc.s.perms[sc.slot(x)].eotT, sc.s.perms[sc.slot(x)].damage = 3, 1
		}, 2},
		{"attached", func(sc *scen, id map[string]CardID, x Obj) {
			sc.s.perms[sc.slot(sc.perm(id["Goldvein Pick"], 0))].attached = sc.slot(x)
		}, 2},
		{"blocking", func(sc *scen, id map[string]CardID, x Obj) {
			at := sc.perm(id["Writhing Chrysalis"], 1)
			sc.s.perms[sc.slot(at)].flags |= pfAttacking | pfBlocked
			sc.s.perms[sc.slot(x)].flags |= pfBlocking
			sc.s.perms[sc.slot(x)].blocking = sc.slot(at)
		}, 2},
	} {
		t.Run(c.name, func(t *testing.T) {
			// Writhing Chrysalis is in the graveyard only to be in the table
			sc, id := offerScen(t, sacPlayCfg(0), []string{offerSpawn, offerSpawn, offerSpawn}, nil, []string{"Writhing Chrysalis"})
			c.do(sc, id, boardObjs(sc.s, id[offerSpawn])[1])
			if got := sacPlays(t, sc.s); len(got) != c.want {
				t.Errorf("offered %v, want %d of the three", got, c.want)
			}
		})
	}
}

// A Treasure, lands and mana creatures get no such play; nor does anyone with the switch off.
func TestSacPlayOnlySpawns(t *testing.T) {
	eachSolver(t, func(t *testing.T, solver uint8) {
		sc, _ := offerScen(t, sacPlayCfg(solver), []string{offerTreasure, "Forest", "Llanowar Elves"}, nil, nil)
		if d := sc.s.Step(); d.N != 1 {
			t.Errorf("%d options, want the pass alone: %v", d.N, d.Options[:d.N])
		}
		cfg := sacPlayCfg(solver)
		for _, seats := range []uint8{0, 2} {
			cfg.SacMana = seats
			sc, _ = offerScen(t, cfg, []string{offerSpawn, "Writhing Chrysalis"}, nil, nil)
			if d := sc.s.Step(); d.N != 1 {
				t.Errorf("SacMana %d: %d options, want the pass alone", seats, d.N)
			}
		}
		cfg.SacMana, cfg.OfferAll, cfg.Solver = 3, 0, 0
		sc, _ = offerScen(t, cfg, []string{offerSpawn, "Writhing Chrysalis"}, nil, nil)
		if d := sc.s.Step(); d.N != 1 {
			t.Errorf("without OfferAll: %d options, want the pass alone", d.N)
		}
	})
}

// The mana is gone when the step ends (CR 106.4), and the menu is the same whether or not the quiet proof answers for it.
func TestSacPlayManaEmptiesAndQuiet(t *testing.T) {
	eachSolver(t, func(t *testing.T, solver uint8) {
		sc, _ := offerScen(t, sacPlayCfg(solver), []string{offerSpawn}, nil, nil)
		s := sc.s
		s.step = kop.StepUpkeep
		if !s.seatQuiet(s.k(), 0) {
			t.Fatal("not a quiet seat: the board no longer tests that")
		}
		if len(sacPlays(t, s)) != 1 {
			t.Fatal("not offered to a seat with nothing else to do")
		}
		sc.do(t, AkActivate, scAny, scAny)
		if s.pl[0].pool[kop.C] != 1 {
			t.Fatal("no {C} floats")
		}
		sc.do(t, AkPass, scAny, scAny)
		sc.do(t, AkPass, scAny, scAny)
		s.Step()
		if s.step == kop.StepUpkeep || s.pl[0].pool[kop.C] != 0 {
			t.Fatalf("step %d with %d {C} floating", s.step, s.pl[0].pool[kop.C])
		}
	})
}

// Path of Annihilation lets the Spawn tap for a mana first: a sacrifice without that would lose it.
func TestSacPlayTapsFirst(t *testing.T) {
	eachSolver(t, func(t *testing.T, solver uint8) {
		for _, tapped := range []bool{false, true} {
			sc, id := offerScen(t, sacPlayCfg(solver), []string{"Path of Annihilation", offerSpawn}, nil, nil)
			s := sc.s
			sp := boardObjs(s, id[offerSpawn])[0]
			if tapped {
				s.perms[sc.slot(sp)].flags |= pfTapped
			}
			sc.do(t, AkActivate, TCode(sp), scAny)
			want := 2
			if tapped {
				want = 1 // and no colour to ask
			} else {
				s.Step()
				s.Apply(MakeAction(AkChoose, 0, 0, kop.R))
			}
			if n := poolTotal(&s.pl[0]); int(n) != want || s.objs[sp].slot != NoSlot {
				t.Errorf("tapped before %v: %d mana, want %d", tapped, n, want)
			}
		}
	})
}

// The mana the Spawn taps for first is any colour the player likes (CR 106.1b, 605.3a): with nothing else on the board, every
// colour is asked, and the {C}{G} pays for a {1}{G} creature.
func TestSacPlayTapsForAnyColour(t *testing.T) {
	eachSolver(t, func(t *testing.T, solver uint8) {
		for col := range uint8(5) {
			sc, id := offerScen(t, sacPlayCfg(solver), []string{"Path of Annihilation", offerSpawn}, []string{"Fanatic of Rhonas"}, nil)
			s := sc.s
			sp := boardObjs(s, id[offerSpawn])[0]
			sc.do(t, AkActivate, TCode(sp), scAny)
			d := s.Step()
			if d.Kind != DkChoose || d.Sub != ChGenManaChoice || d.N != 5 || d.Player != 0 {
				t.Fatalf("decision %d/%d with %d options, want the colour", d.Kind, d.Sub, d.N)
			}
			w := new(State)
			w.CopyFrom(s)
			if w.gameHash() != s.gameHash() {
				t.Fatal("the copy's hash differs")
			}
			s.Apply(MakeAction(AkChoose, 0, 0, col))
			if s.objs[sp].slot != NoSlot || s.pl[0].pool[col] != 1 || s.pl[0].pool[kop.C] != 1 || poolTotal(&s.pl[0]) != 2 {
				t.Fatalf("colour %d: pool %v, Spawn still there %v", col, s.pl[0].pool, s.objs[sp].slot != NoSlot)
			}
			d = s.Step()
			if d.Kind != DkPriority || d.Player != 0 {
				t.Fatalf("decision %d of player %d, want the same player's priority", d.Kind, d.Player)
			}
			cast := false
			for _, a := range d.Options[:d.N] {
				cast = cast || a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id["Fanatic of Rhonas"]
			}
			if cast != (col == kop.G) {
				t.Errorf("colour %d: the {1}{G} creature offered: %v", col, cast)
			}
		}
	})
}

// A Spawn whose own ability waits on the stack, or that a trigger there is about, is not like the others.
func TestSacPlayStackApart(t *testing.T) {
	for _, trig := range []bool{false, true} {
		sc, id := offerScen(t, sacPlayCfg(0), []string{offerSpawn, offerSpawn}, nil, nil)
		s := sc.s
		x, y := s.perms[sc.slot(boardObjs(s, id[offerSpawn])[0])].obj, boardObjs(s, id[offerSpawn])[1]
		if !s.sacPlayAlike(s.k(), sc.slot(x), sc.slot(y)) {
			t.Fatal("two like Spawns told apart")
		}
		e := &s.stack[0]
		e.obj, e.trigObj = NoObj, NoObj
		if trig {
			e.trigObj = x
		} else {
			e.obj = x
		}
		s.sp = 1
		if s.sacPlayAlike(s.k(), sc.slot(x), sc.slot(y)) {
			t.Errorf("trigger object %v: not told apart", trig)
		}
	}
}

// The environment's switch reaches the bots' menu, and the check of the quiet proof allows the play.
func TestSacPlayBotMenuAndShadow(t *testing.T) {
	was, shadow := DebugSacMana, DebugQuietShadow
	defer func() { DebugSacMana, DebugQuietShadow = was, shadow }()
	DebugSacMana, DebugQuietShadow = true, true
	sc, _ := offerScen(t, PlayAllConfig(), []string{offerSpawn}, nil, nil)
	s := sc.s
	s.step = kop.StepUpkeep
	s.g.solveM = 0
	s.BotMenu()
	if len(sacPlays(t, s)) != 1 {
		t.Error("BotMenu doesn't offer it")
	}
}
