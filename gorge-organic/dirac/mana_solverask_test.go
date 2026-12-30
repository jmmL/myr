package dirac

import (
	"maps"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestSolverAsksWhichPayment: where the payments leave different things behind, each is there to be chosen, and none that gives up more
// than another for nothing. want is what castEnds reports: the permanents gone, the life and the energy left.
func TestSolverAsksWhichPayment(t *testing.T) {
	if !DebugSolver {
		t.Skip("the solver's boards")
	}
	const solar, insight, tower, elves, lions = "Solar Transformer", "Eviscerator's Insight", "Phyrexian Tower", "Llanowar Elves", "Savannah Lions"
	const spawn, treasure = "c_0_1_eldrazi_spawn_sac", "c_a_treasure_sac"
	for _, tc := range []struct {
		name  string
		board []string
		card  string
		life  int16
		nrg   uint8
		want  []string
	}{
		{"a Treasure or energy, beside the cost's own sacrifice", []string{"Forest", solar, offerTreasure}, insight, 20, 2, []string{
			solar + "+" + treasure + "; 20 life 2 energy", solar + "; 20 life 1 energy", treasure + "; 20 life 1 energy"}},
		{"which creature for the Tower", []string{tower, elves, lions}, "Accursed Marauder", 20, 0, []string{
			elves + "; 20 life 0 energy", lions + "; 20 life 0 energy"}},
		{"like creatures", []string{tower, lions, lions}, "Accursed Marauder", 20, 0, []string{lions + "; 20 life 0 energy"}},
		{"a Spawn or a Treasure", []string{"Swamp", offerSpawn, offerTreasure}, "Accursed Marauder", 20, 0, []string{
			spawn + "; 20 life 0 energy", treasure + "; 20 life 0 energy"}},
		{"lands alone pay", []string{"Swamp", "Swamp", offerSpawn, offerTreasure}, "Accursed Marauder", 20, 0, []string{"; 20 life 0 energy"}},
		{"a life or a Treasure", []string{"Swamp", "Barbarian Ring", offerTreasure}, "Accursed Marauder", 20, 0, []string{
			"; 19 life 0 energy", treasure + "; 20 life 0 energy"}},
		{"the last life is not among them", []string{"Swamp", "Barbarian Ring", offerTreasure}, "Accursed Marauder", 1, 0, []string{
			treasure + "; 1 life 0 energy"}},
		{"energy or a life", []string{"Forest", "Forest", "Barbarian Ring", solar}, "Reckless Pyrosurfer", 20, 2, []string{
			"; 19 life 2 energy", "; 20 life 1 energy"}},
	} {
		slices.Sort(tc.want)
		got := slices.Sorted(maps.Keys(castEnds(t, tc.board, []string{tc.card}, nil, tc.card, AkCast, tc.life, tc.nrg)))
		if !slices.Equal(got, tc.want) {
			t.Errorf("%s: %q, want %q", tc.name, got, tc.want)
		}
		if len(tc.want) < 2 {
			continue
		}
		DebugNoPayAsk = true
		if n := len(castEnds(t, tc.board, []string{tc.card}, nil, tc.card, AkCast, tc.life, tc.nrg)); n >= len(tc.want) {
			t.Errorf("%s: %d ends unasked: the board no longer shows the choice", tc.name, n)
		}
		DebugNoPayAsk = false
	}
}

// TestSolverPayQuestions: what is asked, before anything is tapped; AkDone says that the payment
// sacrifices nothing.
func TestSolverPayQuestions(t *testing.T) {
	if !DebugSolver {
		t.Skip("the solver's boards")
	}
	cfg := PlayAllConfig()
	cfg.NoElide = true
	sc, id := offerScen(t, cfg, []string{"Swamp", "Barbarian Ring", offerTreasure}, []string{"Accursed Marauder"}, nil)
	s := sc.s
	readySources(s)
	s.BotMenu()
	a, ok := playAt(s, id["Accursed Marauder"], AkCast)
	if !ok {
		t.Fatal("not offered")
	}
	var d Decision
	for s.Apply(a); ; s.Apply(d.Options[0]) {
		if s.StepInto(&d); d.Kind != DkTarget {
			break
		}
	}
	if d.Kind != DkChoose || d.Sub != ChCostSacrifice || d.N != 2 || !slices.ContainsFunc(d.Options[:2], func(a Action) bool { return a.Kind() == AkDone }) {
		t.Fatalf("asked %v %v with %d options, want the Treasure or nothing", d.Kind, d.Sub, d.N)
	}
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		if s.perms[m.first()].flags&pfTapped != 0 {
			t.Error("something is tapped before the answer")
		}
	}
	w := new(State)
	w.CopyFrom(s) // a copy in the middle of the question goes on alike
	for _, s := range []*State{s, w} {
		s.Apply(MakeAction(AkDone, 0, 0, 0))
		if s.StepInto(&d); s.sp != 1 || s.undos != 0 || s.pl[0].life != 19 {
			t.Errorf("paid with the land: %d on the stack, %d life", s.sp, s.pl[0].life)
		}
		if c := coldPayAsk.of(s); len(c) != 1 || c[0] != (payAskRec{}) {
			t.Errorf("the record is not cleared: %+v", c)
		}
	}
}

// TestSolverGivesTheWorse: of two Eldrazi Spawns that differ only in having come this turn the player is not asked, and that one goes.
// Of an attacking one and another they are asked.
func TestSolverGivesTheWorse(t *testing.T) {
	if !DebugSolver {
		t.Skip("the solver's boards")
	}
	for _, worse := range []int{0, 1} {
		for _, attack := range []bool{false, true} {
			cfg := PlayAllConfig()
			cfg.NoElide = true
			sc, id := offerScen(t, cfg, []string{"Swamp", offerSpawn, offerSpawn}, []string{"Accursed Marauder"}, nil)
			s := sc.s
			readySources(s)
			var spawns []Obj
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				if s.cardAt(m.first()) == id[offerSpawn] {
					spawns = append(spawns, s.perms[m.first()].obj)
				}
			}
			s.BotMenu()
			a, ok := playAt(s, id["Accursed Marauder"], AkCast)
			if !ok {
				t.Fatal("not offered")
			}
			p := &s.perms[s.objs[spawns[worse]].slot]
			p.atk, p.nblock = PlayerTarget0+1, 1 // left from an earlier combat
			p.flags |= pfSick
			if attack {
				p.flags = p.flags&^pfSick | pfAttacking | pfTapped
			}
			var d Decision
			s.Apply(a)
			s.StepInto(&d)
			if attack {
				if d.Kind != DkChoose || d.N != 2 {
					t.Errorf("an attacking Spawn and another: asked %v with %d options", d.Kind, d.N)
				}
				continue
			}
			if d.Kind != DkPriority || s.objs[spawns[worse]].slot != NoSlot || s.objs[spawns[1-worse]].slot == NoSlot {
				t.Errorf("Spawn %d came this turn: question %v; in slots %v and %v", worse, d.Kind, s.objs[spawns[0]].slot, s.objs[spawns[1]].slot)
			}
		}
	}
}

// TestSolverTakesTheNamed: of permanents that pay alike the one the player names is the one used, and of alike ones they are not asked about
// the worst goes. want is the options of the question (nil: none), by index of the board's cards named like; the answer is the one given
// (-1: the first), and end the one that is gone or, for a price, tapped.
func TestSolverTakesTheNamed(t *testing.T) {
	if !DebugSolver {
		t.Skip("the solver's boards")
	}
	const solar, tower, lions, pick = "Solar Transformer", "Phyrexian Tower", "Savannah Lions", "Goldvein Pick"
	sickTappedFresh := func(s *State, o []Obj) {
		s.perms[s.objs[o[0]].slot].flags |= pfSick
		s.perms[s.objs[o[1]].slot].flags |= pfTapped
	}
	for _, tc := range []struct {
		name  string
		board []string
		like  string
		card  string
		set   func(s *State, o []Obj)
		want  []int
		give  int
		end   int
	}{
		{"three Spawns", []string{"Swamp", offerSpawn, offerSpawn, offerSpawn}, offerSpawn, "Accursed Marauder", sickTappedFresh, nil, -1, 1},
		{"three Spawns and a Treasure", []string{"Swamp", offerSpawn, offerSpawn, offerSpawn, offerTreasure}, offerSpawn, "Accursed Marauder", sickTappedFresh, []int{1}, 1, 1},
		{"two like Spawns and a Treasure", []string{"Swamp", offerSpawn, offerSpawn, offerTreasure}, offerSpawn, "Accursed Marauder", nil, []int{0}, 0, 0},
		{"a price: the first of two", []string{"Forest", "Forest", "Barbarian Ring", solar, solar}, solar, "Reckless Pyrosurfer",
			func(s *State, o []Obj) { s.perms[s.objs[o[0]].slot].p1 = 5 }, []int{0}, 0, 0},
		{"a price: the first of two, the counters on the other", []string{"Forest", "Forest", "Barbarian Ring", solar, solar}, solar, "Reckless Pyrosurfer",
			func(s *State, o []Obj) { s.perms[s.objs[o[1]].slot].p1 = 5 }, []int{0}, 0, 0},
		{"two like Lions", []string{tower, lions, lions}, lions, "Accursed Marauder", nil, nil, -1, -1},
		{"one Lions goes at the end step anyway: it", []string{tower, lions, lions}, lions, "Accursed Marauder",
			func(s *State, o []Obj) { s.dly[0], s.ndly = delayed{obj: o[0], creator: NoObj}, 1 }, []int{0, 1}, 0, 0},
		{"one Lions goes at the end step anyway: the other", []string{tower, lions, lions}, lions, "Accursed Marauder",
			func(s *State, o []Obj) { s.dly[0], s.ndly = delayed{obj: o[0], creator: NoObj}, 1 }, []int{0, 1}, 1, 1},
		{"one Lions has counters: it", []string{tower, lions, lions}, lions, "Accursed Marauder",
			func(s *State, o []Obj) { s.perms[s.objs[o[0]].slot].p1 = 1 }, []int{0, 1}, 0, 0},
		{"one Lions has counters: the other", []string{tower, lions, lions}, lions, "Accursed Marauder",
			func(s *State, o []Obj) { s.perms[s.objs[o[0]].slot].p1 = 1 }, []int{0, 1}, 1, 1},
		{"one Lions holds a card in exile", []string{tower, lions, lions}, lions, "Accursed Marauder",
			func(s *State, o []Obj) { s.g.links[0].src, s.g.nlinks = o[1], 1 }, []int{0, 1}, 1, 1},
		{"one Lions is equipped", []string{tower, lions, lions, pick}, lions, "Accursed Marauder", func(s *State, o []Obj) {
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				if q := &s.perms[m.first()]; !s.isCreature(s.k(), m.first()) && s.k().t.Cards[s.cardAt(m.first())].Types&kop.TLand == 0 {
					q.attached = s.objs[o[0]].slot
				}
			}
		}, []int{0, 1}, 1, 1},
		{"the spell's own target is one of two Lions", []string{tower, lions, lions}, lions, "Fake Your Own Death", nil, []int{0, 1}, 1, 1},
	} {
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, tc.board, []string{tc.card}, nil)
		s := sc.s
		readySources(s)
		s.g.energy[0] = 2
		var like []Obj
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			if s.cardAt(m.first()) == id[tc.like] {
				like = append(like, s.perms[m.first()].obj)
			}
		}
		if tc.set != nil {
			tc.set(s, like)
		}
		s.BotMenu()
		a, ok := playAt(s, id[tc.card], AkCast)
		if !ok {
			t.Errorf("%s: not offered", tc.name)
			continue
		}
		var d Decision
		asked := map[int]bool{}
		s.Apply(a)
		if s.StepInto(&d); d.Kind == DkTarget {
			for _, a := range d.Options[:d.N] {
				if Obj(a.Source()) == like[0] || a.Target() == TCode(like[0]) {
					s.Apply(a)
					break
				}
			}
		}
		for s.StepInto(&d); d.Kind == DkChoose && (d.Sub == ChCostSacrifice || d.Sub == ChCostTap); s.StepInto(&d) {
			do := d.Options[0]
			for _, a := range d.Options[:d.N] {
				if i := slices.Index(like, Obj(a.Source())); a.Kind() == AkChoose && i >= 0 {
					asked[i] = true
					if i == tc.give {
						do = a
					}
				}
			}
			s.Apply(do)
		}
		if got := slices.Sorted(maps.Keys(asked)); !slices.Equal(got, tc.want) {
			t.Errorf("%s: asked about %v, want %v", tc.name, got, tc.want)
		}
		if s.undos != 0 || s.sp != 1 {
			t.Errorf("%s: not cast", tc.name)
		}
		for i, o := range like {
			sl := s.objs[o].slot
			if used := sl == NoSlot || tc.like == solar && s.perms[sl].flags&pfTapped != 0; tc.end >= 0 && used != (i == tc.end) {
				t.Errorf("%s: number %d used %v, want number %d", tc.name, i, used, tc.end)
			}
		}
	}
}

// TestSolverHugeBoard: a hundred and forty lands that make mana for mana, and one Elvish Archdruid that makes a hundred mana, whose
// Elves are tapped: it pays for the largest X the engine asks for (maxXAsk).
func TestSolverHugeBoard(t *testing.T) {
	if !DebugSolver {
		t.Skip("the solver's boards")
	}
	cast := func(name string, board []string, card string, x int) {
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, board, []string{card}, nil)
		s := sc.s
		readySources(s)
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			if elf, ok := id["Llanowar Elves"]; ok && s.cardAt(m.first()) == elf {
				s.perms[m.first()].flags |= pfTapped
			}
		}
		s.BotMenu()
		a, ok := playAt(s, id[card], AkCast)
		if !ok {
			t.Errorf("%s: %s is not offered", name, card)
			return
		}
		var d Decision
		s.Apply(a)
		for s.StepInto(&d); d.Kind != DkPriority; s.StepInto(&d) {
			do := d.Options[0]
			if d.Kind == DkChoose && d.Sub == ChX {
				if do = d.Options[d.N-1]; int(d.N)-1 < x {
					t.Errorf("%s: X is %d at most, want %d", name, d.N-1, x)
				}
			}
			s.Apply(do)
		}
		if s.undos != 0 || s.sp != 1 {
			t.Errorf("%s: not cast", name)
		}
	}
	cast("Hidden Grottos", append(slices.Repeat([]string{"Hidden Grotto"}, 140), "Mountain"), "Reckless Pyrosurfer", 0)
	cast("a hundred Elves", append(slices.Repeat([]string{"Llanowar Elves"}, 99), "Elvish Archdruid"), "Genesis Wave", 60)
	cast("36,100 mana", slices.Repeat([]string{"Elvish Archdruid"}, 190), "Genesis Wave", 60)
}
