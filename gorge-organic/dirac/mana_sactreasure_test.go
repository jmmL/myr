package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// sacTreCfg is the bots' menu with a Treasure's sacrifice as a play for both seats, and no Spawn's.
func sacTreCfg(solver uint8) Config {
	cfg := sacPlayCfg(solver)
	cfg.SacMana, cfg.SacTreasure = 0, 3
	return cfg
}

// A Treasure is sacrificed at instant speed for each colour, which is the next question; its controller keeps priority, and the
// mana is gone when the step ends (CR 605.3a, 106.4, 117.3c).
func TestSacTreasureColours(t *testing.T) {
	eachSolver(t, func(t *testing.T, solver uint8) {
		for col := range uint8(5) {
			sc, id := offerScen(t, sacTreCfg(solver), []string{offerTreasure, offerTreasure, "Llanowar Elves"}, nil, nil)
			s := sc.s
			s.active, s.step = 1, kop.StepUpkeep
			got := sacPlays(t, s)
			if len(got) != 1 {
				t.Fatalf("offered %v, want one of two like Treasures", got)
			}
			sc.do(t, AkActivate, TCode(got[0]), scAny)
			d := s.Step()
			if d.Kind != DkChoose || d.Sub != ChGenManaChoice || d.N != 5 || d.Player != 0 {
				t.Fatalf("decision %d/%d with %d options, want the colour", d.Kind, d.Sub, d.N)
			}
			s.Apply(MakeAction(AkChoose, 0, 0, col))
			if s.objs[got[0]].slot != NoSlot || s.pl[0].pool[col] != 1 || poolTotal(&s.pl[0]) != 1 || len(boardObjs(s, id[offerTreasure])) != 1 {
				t.Fatalf("colour %d: pool %v, still there %v", col, s.pl[0].pool, s.objs[got[0]].slot != NoSlot)
			}
			if d = s.Step(); d.Kind != DkPriority || d.Player != 0 {
				t.Fatalf("decision %d of player %d, want the same player's priority", d.Kind, d.Player)
			}
			sc.do(t, AkPass, scAny, scAny)
			sc.do(t, AkPass, scAny, scAny)
			if s.Step(); poolTotal(&s.pl[0]) != 0 {
				t.Errorf("%v still floats after the step", s.pl[0].pool)
			}
		}
	})
}

// The mana pays for a spell while the lands stay untapped.
func TestSacTreasureKeepsLand(t *testing.T) {
	eachSolver(t, func(t *testing.T, solver uint8) {
		sc, id := offerScen(t, sacTreCfg(solver), []string{"Forest", "Island", offerTreasure}, []string{"Fanatic of Rhonas"}, nil)
		s := sc.s
		sc.do(t, AkActivate, scAny, scAny)
		s.Step()
		s.Apply(MakeAction(AkChoose, 0, 0, 0))
		sc.do(t, AkCast, scAny, scAny)
		if d := s.Step(); d.Kind != DkPriority || s.sp != 1 {
			t.Fatalf("decision kind %d with %d on the stack", d.Kind, s.sp)
		}
		if s.Tapped(boardObjs(s, id["Island"])[0]) || !s.Tapped(boardObjs(s, id["Forest"])[0]) {
			t.Error("the Island was tapped, or the Forest not")
		}
	})
}

// Only an untapped Treasure, once for those alike however new, and each kind by its own switch and seat.
func TestSacTreasureOffers(t *testing.T) {
	cfg := func(spawn, treasure uint8) Config {
		c := sacPlayCfg(0)
		c.SacMana, c.SacTreasure = spawn, treasure
		return c
	}
	for _, c := range []struct {
		name string
		cfg  Config
		do   func(sc *scen, x Obj)
		want int
	}{
		{"both", cfg(3, 3), nil, 2},
		{"Treasures", cfg(0, 3), nil, 1},
		{"Spawns", cfg(3, 0), nil, 1},
		{"none", cfg(0, 0), nil, 0},
		{"the other seat's", cfg(0, 2), nil, 0},
		{"one new", cfg(0, 3), func(sc *scen, x Obj) { sc.s.perms[sc.slot(x)].flags |= pfSick }, 1},
		{"one tapped", cfg(0, 3), func(sc *scen, x Obj) { sc.s.perms[sc.slot(x)].flags |= pfTapped }, 1},
	} {
		t.Run(c.name, func(t *testing.T) {
			sc, id := offerScen(t, c.cfg, []string{offerTreasure, offerTreasure, offerSpawn}, nil, nil)
			if c.do != nil {
				c.do(sc, boardObjs(sc.s, id[offerTreasure])[0])
			}
			if got := sacPlays(t, sc.s); len(got) != c.want {
				t.Errorf("offered %v, want %d", got, c.want)
			}
		})
	}
	for i := range 2 { // of two alike the new one goes, whichever slot it is in
		sc, id := offerScen(t, cfg(0, 3), []string{offerTreasure, offerTreasure}, nil, nil)
		x := boardObjs(sc.s, id[offerTreasure])[i]
		sc.s.perms[sc.slot(x)].flags |= pfSick
		if got := sacPlays(t, sc.s); len(got) != 1 || got[0] != x {
			t.Errorf("offered %v, want the new Treasure %d", got, x)
		}
	}
	sc, id := offerScen(t, cfg(0, 3), []string{offerTreasure}, nil, nil)
	sc.s.perms[sc.slot(boardObjs(sc.s, id[offerTreasure])[0])].flags |= pfTapped
	if got := sacPlays(t, sc.s); len(got) != 0 {
		t.Error("a tapped Treasure is offered")
	}
}

// Copies made while the colour is asked go on alike, and the state's hash tells the Treasure asked about.
func TestSacTreasureAskCopies(t *testing.T) {
	sc, id := offerScen(t, sacTreCfg(0), []string{offerTreasure}, nil, nil)
	s := sc.s
	sc.do(t, AkActivate, TCode(boardObjs(s, id[offerTreasure])[0]), scAny)
	w := new(State)
	w.CopyFrom(s)
	if w.gameHash() != s.gameHash() {
		t.Fatal("the copy's hash differs")
	}
	w.Step()
	w.Apply(MakeAction(AkChoose, 0, 0, 3))
	if w.pl[0].pool[kop.R] != 1 || s.objs[boardObjs(s, id[offerTreasure])[0]].slot == NoSlot {
		t.Errorf("copy's pool %v", w.pl[0].pool)
	}
}
