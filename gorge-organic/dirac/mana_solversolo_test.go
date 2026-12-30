package dirac

import "testing"

// notSolver skips a case that turns a part of the old payments off, or that
// expects a play listed directly which the solver's seats reach by a sacrifice
// for mana of its own (mana_solversolo.go), when the tests run with the solver.
func notSolver(cfg Config, old bool) bool { return DebugSolver && cfg.OfferAll != 0 && old }

// TestSolverSoloSacrifice: a sacrifice for mana that opens a target or a larger
// amount is a play of its own (CR 605.3a, 601.2c), and one that opens nothing isn't.
func TestSolverSoloSacrifice(t *testing.T) {
	defer func(was bool) { DebugSolver = was }(DebugSolver)
	DebugSolver = true
	const nantuko, tower = "Springheart Nantuko", "Phyrexian Tower"
	for _, tc := range []struct {
		name   string
		board  []string
		spell  string
		kind   ActionKind
		solo   string // the permanent whose sacrifice for mana is offered; "": none is
		target string // what the cast can then target
		x      int    // or the largest X
	}{
		{"the Worm from the graveyard", []string{tower, "Reef Worm", "Swamp", "Mountain"}, "Pyretic Rebirth", AkCast, tower, "Reef Worm", 0},
		{"a Treasure for X", []string{tower, "Gleaming Barrier", "Swamp"}, "Exsanguinate", AkCast, tower, "", 2},
		{"no Treasure for X", []string{tower, "Savannah Lions", "Swamp"}, "Exsanguinate", AkCast, "", "", 1},
		{"bestowed on the freed Nantuko", []string{offerSpawn, "Forest", nantuko}, "Trickster's Elk", AkBestow, offerSpawn, nantuko, 0},
		{"bestowed for four", []string{offerSpawn, "Plains", "Plains", "Plains", nantuko}, "Nyxborn Unicorn", AkBestow, offerSpawn, nantuko, 0},
		{"the Tower takes the Spawn", []string{offerSpawn, "Forest", "Forest", "Forest", tower, nantuko}, "Glasswing Grace", AkCast, tower, nantuko, 0},
	} {
		sc, id, o := aeScen(t, PlayAllConfig(), tc.board, "hand", tc.spell)
		s, k := sc.s, sc.k
		untapOwn(s)
		if n := len(tc.board) - 1; tc.board[n] == nantuko {
			worn, spawn := s.slotOfCard(id[nantuko]), s.slotOfCard(id[offerSpawn])
			s.perms[worn].attached = spawn
			s.touchSl(worn)
			s.touchSl(spawn)
			s.refreshTy(k)
		}
		var d Decision
		s.StepInto(&d)
		found, solos := false, 0
		for _, a := range d.Options[:d.N] {
			if !s.sacSoloAct(k, a) && !s.freeHostAct(k, a) {
				continue
			}
			if solos++; tc.solo == "" {
				t.Errorf("%s: %s is offered", tc.name, k.t.Cards[s.objs[Obj(a.Source())].card].Name)
			}
			soloWalk(s, a, func(w *State, e *Decision) {
				for _, c := range e.Options[:e.N] {
					if c.Kind() != tc.kind || c.Source() != TCode(o) {
						continue
					}
					for _, x := range w.solverAnswerSet(c, 0) {
						switch {
						case tc.target != "" && x.Kind() == AkTarget && IsObjTarget(x.Target()):
							found = found || k.t.Cards[w.objs[Obj(x.Target())].card].Name == tc.target
						case tc.target == "" && x.Kind() == AkChoose:
							found = found || int(x.Mode()) == tc.x
						}
					}
				}
			})
		}
		if (solos != 0) != (tc.solo != "") || found != (tc.solo != "") {
			t.Errorf("%s: %d such plays, and what they are for is found: %v", tc.name, solos, found)
		}
	}
}

// soloWalk makes the sacrifice a, with each permanent it may take, lets its
// triggers resolve and shows the menu then to see.
func soloWalk(s *State, a Action, see func(w *State, d *Decision)) {
	p := s.prio
	at := new(State)
	at.CopyFrom(s)
	at.cfg |= cfgNoElide
	at.Apply(a)
	var q Decision
	at.StepInto(&q)
	vics := []Action{0}
	if q.Kind != DkPriority {
		vics = append(vics[:0], q.Options[:q.N]...)
	}
	for _, v := range vics {
		w := new(State)
		w.CopyFrom(at)
		if v != 0 {
			w.Apply(v)
		}
		var d Decision
		for w.StepInto(&d); d.Kind != DkNone && (d.Kind != DkPriority || w.sp > s.sp || d.Player != p); w.StepInto(&d) {
			b := d.Options[0]
			if d.Kind == DkPriority {
				b = MakeAction(AkPass, 0, 0, 0)
			}
			w.Apply(b)
		}
		see(w, &d)
	}
}

// TestSolverVaultWithTower: Spymaster's Vault's "{B}, {T}: Target creature you control connives X", its {B} from
// Phyrexian Tower. The target is chosen first and either creature is sacrificed, the target too (CR 601.2c, 601.2g, 602.2b).
func TestSolverVaultWithTower(t *testing.T) {
	defer func(was bool) { DebugSolver = was }(DebugSolver)
	DebugSolver = true
	board := []string{"Serra Angel", "Savannah Lions", "Spymaster's Vault", "Phyrexian Tower"}
	ends := map[string]bool{}
	for aim := range 2 {
		for pick := range 2 {
			sc, id := sacScen(t, board, nil)
			s := sc.s
			a, ok := playAt(s, id["Spymaster's Vault"], AkActivate)
			if !ok {
				t.Fatal("not offered")
			}
			var d Decision
			s.Apply(a)
			if s.StepInto(&d); d.Kind != DkTarget || d.N != 2 {
				t.Fatalf("%d targets", d.N)
			}
			s.Apply(d.Options[aim])
			if s.StepInto(&d); d.Sub != ChCostSacrifice || d.N != 2 {
				t.Fatalf("%d permanents to sacrifice", d.N)
			}
			gone := Obj(d.Options[pick].Source())
			s.Apply(d.Options[pick])
			if s.StepInto(&d); d.Kind != DkPriority || s.sp != 1 || s.objs[gone].slot != NoSlot {
				t.Fatalf("target %d, sacrifice %d: %d on the stack", aim, pick, s.sp)
			}
			ends[sc.k.t.Cards[s.objs[Obj(s.stack[0].tgt[0])].card].Name+" without "+sc.k.t.Cards[s.objs[gone].card].Name] = true
		}
	}
	if len(ends) != 4 {
		t.Errorf("%v", ends)
	}
}
