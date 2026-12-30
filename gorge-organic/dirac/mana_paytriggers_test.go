package dirac

import (
	"testing"
)

// payTrigCast casts card (or activates it) every way 200 random answers find, up
// to the next priority. It reports the casts finished with something sacrificed, how many of them have the
// spell at the bottom of the stack with a trigger above it, how many have had a
// trigger resolve already (either life total moved, or a new permanent came),
// and the casts taken back.
func payTrigCast(t *testing.T, sc *scen, card CardID) (done, above, early, back int) {
	t.Helper()
	s, w, r := sc.s, new(State), coverRNG(601)
	var d Decision
	s.StepInto(&d)
	life := [2]int32{int32(s.pl[0].life), int32(s.pl[1].life)}
	n0, have := s.nobj, s.ctrlM[0].count()
	for try := 0; try < 200; try++ {
		w.CopyFrom(s)
		w.StepInto(&d)
		var casts []Action
		for _, a := range d.Options[:d.N] {
			if a.Kind() != AkPass && s.objs[Obj(a.Source())].card == card {
				casts = append(casts, a)
			}
		}
		if len(casts) == 0 {
			return
		}
		undos := w.undos
		w.Apply(casts[r.n(len(casts))])
		w.StepInto(&d)
		for i := 0; i < 80 && d.Kind != DkPriority && d.Kind != DkNone; i++ {
			w.Apply(d.Options[r.n(int(d.N))])
			w.StepInto(&d)
		}
		if w.undos != undos {
			back++
			continue
		}
		if w.ctrlM[0].count() == have {
			continue // paid with no sacrifice (X = 0)
		}
		done++
		if w.sp >= 2 && w.stack[0].card == card {
			above++
		}
		if int32(w.pl[0].life) != life[0] || int32(w.pl[1].life) != life[1] || w.nobj != n0 {
			early++
		}
		if !w.offerAll(0) || w.payHeld() || w.pool != nil && w.pool.payHold != nil {
			t.Fatal("the hold outlived the play")
		}
	}
	return
}

// TestPaymentTriggersWait: what a sacrifice for mana triggers goes on the stack
// above the spell it paid for, and nothing of it has happened when the caster
// next gets priority (CR 601.2g, 601.2i, 603.3). Gorge's order, which the
// comparison settings keep, resolves it first.
func TestPaymentTriggersWait(t *testing.T) {
	for _, c := range []struct {
		name, card string
		board      []string
		always     bool // gorge's order has it right too: the payment is planned during the cast
	}{
		{"a Spawn pays a creature spell", "Bark-Knuckle Boxer", []string{"Nadier's Nightblade", offerSpawn, "Forest"}, true},
		{"a Spawn pays an instant", "Cache Grab", []string{"Nadier's Nightblade", offerSpawn, "Forest"}, true},
		{"a Treasure pays", "Bark-Knuckle Boxer", []string{"Nadier's Nightblade", offerTreasure, "Forest"}, true},
		{"a Spawn pays an activation", "Basking Broodscale", []string{"Nadier's Nightblade", offerSpawn, "Forest", "Basking Broodscale"}, true},
		{"a Spawn pays for X", "Wildwood Scourge", []string{"Nadier's Nightblade", offerSpawn, offerSpawn, "Forest"}, false},
		{"emerge", "Crabomination", []string{"Nadier's Nightblade", offerSpawn, offerSpawn, "Swamp", "Swamp", "Swamp", "Swamp", "Goldvein Pick"}, true},
		{"Spawns under Path of Annihilation", "Titans' Vanguard", []string{"Nadier's Nightblade", "Path of Annihilation", offerSpawn, offerSpawn, "Forest", "Forest", "Forest"}, false},
		{"Phyrexian Tower", "Wurmcoil Larva", []string{"Phyrexian Tower", "Thought-Knot Seer", "Swamp", "Swamp", "Swamp"}, false},
		{"an ability of the spell's targets a graveyard", "Abyssal Harvester", []string{"Phyrexian Tower", "Thought-Knot Seer", "Swamp"}, false},
	} {
		for _, plan := range []bool{false, true} { // without and with Config.PlanFees, as bots and people play
			if DebugSolver && plan && c.name == "Spawns under Path of Annihilation" {
				continue // (their taps pay it all)
			}
			run := func(early bool) (int, int, int, int) {
				DebugPayTriggersEarly = early
				defer func() { DebugPayTriggersEarly = false }()
				cfg := PlayAllConfig()
				cfg.NoElide, cfg.PlanFees = true, plan
				hand := []string{c.card}
				if c.board[len(c.board)-1] == c.card {
					hand = nil // its ability is activated
				}
				sc, id := offerScen(t, cfg, c.board, hand, nil)
				sc.hand(id["Forest"], 1) // Thought-Knot Seer's "target opponent draws" shows in the hand size only
				return payTrigCast(t, sc, id[c.card])
			}
			done, above, early, back := run(false)
			if done == 0 || above != done || early != 0 || back != 0 {
				t.Errorf("%s, PlanFees %v: %d casts, %d with the trigger above the spell, %d with an effect already, %d taken back", c.name, plan, done, above, early, back)
			}
			if DebugSolver && plan {
				continue
			}
			done2, above2, early2, _ := run(true)
			if done2 == 0 || (above2 == done2 && early2 == 0) != (c.always || plan && c.card == "Wildwood Scourge") { // (PlanFees asks X first, mana_xfirst.go)
				t.Errorf("%s, PlanFees %v, the mutation switch: %d casts, %d with the trigger above the spell, %d with an effect already", c.name, plan, done2, above2, early2)
			}
		}

	}
}

// TestPaymentRestsOnItsTrigger: Phyrexian Tower sacrifices Gleaming Barrier for
// {B}{B}, and the Treasure its trigger makes is the fifth mana. That needs the
// trigger to resolve, so the mana abilities are activated before the cast (CR
// 605.3a, 117.4): the play stays on the menu and is paid in full.
func TestPaymentRestsOnItsTrigger(t *testing.T) {
	for _, plan := range []bool{false, true} {
		paymentRests(t, plan)
	}
}

func paymentRests(t *testing.T, plan bool) {
	cfg := PlayAllConfig()
	cfg.NoElide, cfg.PlanFees = true, plan
	const card = "Wurmcoil Larva" // {3}{B}{B}
	menu := func(early bool) (offered bool, done, back int) {
		DebugPayTriggersEarly = early
		defer func() { DebugPayTriggersEarly = false }()
		sc, id := offerScen(t, cfg, []string{"Phyrexian Tower", "Gleaming Barrier", "Swamp", "Swamp"}, []string{card}, nil)
		var d Decision
		_, offered = offeredAction(sc.s, &d, func(a Action) bool {
			return a.Kind() == AkCast && sc.s.objs[Obj(a.Source())].card == id[card]
		})
		done, _, _, back = payTrigCast(t, sc, id[card])
		return
	}
	o1, d1, b1 := menu(false)
	o2, d2, b2 := menu(true)
	if !o1 || d1 == 0 || o1 != o2 || d1 != d2 || b1 != b2 {
		t.Errorf("waiting triggers: offered %v, %d cast, %d taken back; before: %v, %d, %d", o1, d1, b1, o2, d2, b2)
	}
	t.Logf("offered %v, %d cast, %d taken back", o1, d1, b1)
}

// TestPaymentTriggersKeepX: the greatest X that only the triggers' Treasure pays
// stays on the menu.
func TestPaymentTriggersKeepX(t *testing.T) {
	if DebugSolver {
		t.Skip("the sacrifice is a play of its own: TestSolverSoloSacrifice")
	}
	for _, c := range []struct {
		card  string
		board []string
		x     int
	}{
		{"Exsanguinate", []string{"Phyrexian Tower", "Gleaming Barrier", "Swamp"}, 2},
		{"Stargaze", []string{"Phyrexian Tower", "Gleaming Barrier", "Swamp"}, 2},
		{"Exsanguinate", []string{"Phyrexian Tower", "Gleaming Barrier"}, 1},
	} {
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, c.board, []string{c.card}, nil)
		var d Decision
		a, ok := offeredAction(sc.s, &d, func(a Action) bool {
			return a.Kind() == AkCast && sc.s.objs[Obj(a.Source())].card == id[c.card]
		})
		if !ok {
			t.Fatalf("%s is not offered", c.card)
		}
		undos := sc.s.undos
		sc.s.Apply(a)
		sc.s.StepInto(&d)
		if d.Sub != ChX || int(d.N) != c.x+1 {
			t.Errorf("%s over %v: question %d with %d options, want X up to %d", c.card, c.board, d.Sub, d.N, c.x)
			continue
		}
		for _, o := range d.Options[:d.N] {
			if int(o.Mode()) == c.x {
				sc.s.Apply(o)
				break
			}
		}
		sc.s.StepInto(&d)
		if sc.s.undos != undos || sc.s.sp != 1 {
			t.Errorf("%s: X = %d was taken back", c.card, c.x)
		}
	}
}

// TestPaymentRestsOnItsTriggerNarrow is the same cast on the bots' narrow menu
// (Config.PlanFees, not every play offered): what is offered is paid, never
// taken back.
func TestPaymentRestsOnItsTriggerNarrow(t *testing.T) {
	cfg := PlayAllConfig()
	cfg.OfferAll, cfg.NoElide, cfg.PlanFees = 0, true, true
	sc, id := offerScen(t, cfg, []string{"Phyrexian Tower", "Gleaming Barrier", "Swamp", "Swamp"}, []string{"Wurmcoil Larva"}, nil)
	var d Decision
	a, ok := offeredAction(sc.s, &d, func(a Action) bool {
		return a.Kind() == AkCast && sc.s.objs[Obj(a.Source())].card == id["Wurmcoil Larva"]
	})
	if !ok {
		t.Fatal("Wurmcoil Larva is not offered")
	}
	undos := sc.s.undos
	sc.s.Apply(a)
	for range 20 {
		if sc.s.StepInto(&d); d.Kind == DkPriority {
			break
		}
		sc.s.Apply(d.Options[0])
	}
	if sc.s.undos != undos || sc.s.sp == 0 {
		t.Errorf("the cast was taken back: %d undos, %d on the stack", sc.s.undos-undos, sc.s.sp)
	}
}

// TestPaymentTargetsWhatItPaid: Phyrexian Tower takes Reef Worm for Pyretic Rebirth.
// A cast that returns that very Worm sacrificed it before the cast, when its targets
// were chosen (CR 601.2c, 601.2g), so the Worm's trigger is below the spell.
func TestPaymentTargetsWhatItPaid(t *testing.T) {
	for _, plan := range []bool{false, true} {
		if DebugSolver && plan {
			continue // the sacrifice is a play of its own: TestSolverSoloSacrifice
		}
		cfg := PlayAllConfig()
		cfg.NoElide, cfg.PlanFees = true, plan
		sc, id := offerScen(t, cfg, []string{"Phyrexian Tower", "Reef Worm", "Swamp", "Mountain"}, []string{"Pyretic Rebirth"}, []string{"Bark-Knuckle Boxer"})
		s, w, r := sc.s, new(State), coverRNG(607)
		worm := 0
		for try := 0; try < 200; try++ {
			w.CopyFrom(s)
			var d Decision
			a, ok := offeredAction(w, &d, func(a Action) bool {
				return a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id["Pyretic Rebirth"]
			})
			if !ok {
				t.Fatal("Pyretic Rebirth is not offered")
			}
			undos := w.undos
			w.Apply(a)
			for w.StepInto(&d); d.Kind != DkPriority; w.StepInto(&d) {
				w.Apply(d.Options[r.n(int(d.N))])
			}
			if w.undos != undos || w.sp != 2 {
				t.Fatalf("PlanFees %v: %d taken back, %d on the stack", plan, w.undos-undos, w.sp)
			}
			for i := range w.stack[:w.sp] {
				if e := &w.stack[i]; e.kind == seSpell && w.objs[Obj(e.tgt[0])].card == id["Reef Worm"] {
					worm++
					if i == 0 {
						t.Fatalf("PlanFees %v: the Worm's trigger waited for a spell that targets the sacrificed Worm", plan)
					}
				}
			}
		}
		if worm == 0 {
			t.Fatalf("PlanFees %v: no cast returned the Worm", plan)
		}
	}
}

// TestSpareSacrificeDropped: two Eldrazi Spawns under Path of Annihilation tap for
// {G}{G} and one sacrifice pays Eladamri's {1}: the other Spawn stays. With Azlask
// tapped too, no sacrifice is needed for the {W}{U}{B}{R}{G} of its ability.
func TestSpareSacrificeDropped(t *testing.T) {
	const eladamri, azlask = "Eladamri, Korvecdal", "Azlask, the Swelling Scourge"
	for _, c := range []struct {
		play           string
		board, hand    []string
		kind           ActionKind
		sacs, sacsKeep int
	}{
		{eladamri, []string{"Nadier's Nightblade"}, []string{eladamri}, AkCast, 1, 2},
		{azlask, []string{azlask, "Forest", "Swamp"}, nil, AkActivate, 0, 1},
	} {
		for _, keep := range []bool{false, true} {
			for _, plan := range []bool{false, true} {
				cfg := PlayAllConfig()
				cfg.NoElide, cfg.PlanFees = true, plan
				if notSolver(cfg, keep && plan) {
					continue
				}
				sc, id := offerScen(t, cfg, append(c.board, "Path of Annihilation", offerSpawn, offerSpawn), c.hand, nil)
				DebugKeepSpareSacs = keep
				s := sc.s
				have := s.ctrlM[0].count()
				var d Decision
				a, ok := offeredAction(s, &d, func(a Action) bool {
					return a.Kind() == c.kind && s.objs[Obj(a.Source())].card == id[c.play]
				})
				if !ok {
					DebugKeepSpareSacs = false
					t.Fatalf("%s: not offered", c.play)
				}
				s.Apply(a)
				s.StepInto(&d)
				for i := 0; i < 20 && d.Kind != DkPriority; i++ {
					s.Apply(d.Options[0])
					s.StepInto(&d)
				}
				DebugKeepSpareSacs = false
				want := c.sacs
				if keep {
					want = c.sacsKeep
				}
				if got := have - s.ctrlM[0].count(); s.undos != 0 || s.sp == 0 || s.stack[0].card != id[c.play] || got != want {
					t.Errorf("%s, keep %v, PlanFees %v: %d sacrificed, want %d; %d taken back", c.play, keep, plan, got, want, s.undos)
				}
			}
		}
	}
}

// TestPaymentFreesABestowedAura: an Eldrazi Spawn wearing a bestowed Glyph Elemental
// is sacrificed for Fell's mana. The Elemental is an Aura until the next state-based
// check, which waits for the cast to end (CR 702.103f, 704.3), so Fell can take it
// only if the Spawn was sacrificed before the cast, and then Nadier's Nightblade's
// trigger has resolved before the sorcery is cast.
func TestPaymentFreesABestowedAura(t *testing.T) {
	for _, plan := range []bool{false, true} {
		for _, land := range []string{"Phyrexian Tower", "Swamp"} {
			cfg := PlayAllConfig()
			cfg.NoElide, cfg.PlanFees = true, plan
			sc, id := offerScen(t, cfg, []string{land, "Nadier's Nightblade", offerSpawn, "Glyph Elemental"}, []string{"Fell"}, nil)
			s, w, r := sc.s, new(State), coverRNG(611)
			sl := map[CardID]Slot{}
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				sl[s.cardAt(m.first())] = m.first()
			}
			s.attachTo(sc.k, sl[id["Glyph Elemental"]], sl[id[offerSpawn]])
			cast := 0
			for try := 0; try < 120; try++ {
				w.CopyFrom(s)
				var d Decision
				a, ok := offeredAction(w, &d, func(a Action) bool {
					return a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id["Fell"]
				})
				if !ok {
					t.Fatalf("PlanFees %v, %s: Fell is not offered", plan, land)
				}
				w.Apply(a)
				for w.StepInto(&d); d.Kind != DkPriority; w.StepInto(&d) {
					w.Apply(d.Options[r.n(int(d.N))])
				}
				for i := range w.stack[:w.sp] {
					if e := &w.stack[i]; e.kind == seSpell {
						cast++
						if w.objs[Obj(e.tgt[0])].card == id["Glyph Elemental"] && w.sp != 1 {
							t.Fatalf("PlanFees %v, %s: Fell targets the freed Elemental with the sacrifice's trigger still on the stack", plan, land)
						}
					}
				}
			}
			if cast == 0 {
				t.Fatalf("PlanFees %v, %s: Fell was never cast", plan, land)
			}
		}
	}
}

// TestHybridCastTapsItsOnlyTarget: Path of Annihilation gives the Eldrazi Spawn
// "{T}: Add one mana of any color", so it pays Revitalizing Repast's {B/G} and
// stays to be the only target (CR 601.2c, 601.2g). Its own sacrifice makes {C},
// which doesn't pay; nor does a Spawn that came this turn tap (CR 302.6).
func TestHybridCastTapsItsOnlyTarget(t *testing.T) {
	for _, plan := range []bool{false, true} {
		for _, c := range []struct {
			name, enchantment string
			sick, want        bool
		}{
			{"the Spawn taps", "Path of Annihilation", false, true},
			{"a Spawn that came this turn", "Path of Annihilation", true, false},
			{"no grant", "Forest", false, false},
		} {
			cfg := PlayAllConfig()
			cfg.NoElide, cfg.PlanFees = true, plan
			const card = "Revitalizing Repast"
			sc, id := offerScen(t, cfg, []string{c.enchantment, offerSpawn}, []string{card}, nil)
			s := sc.s
			var spawn Slot
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				switch s.cardAt(m.first()) {
				case id[offerSpawn]:
					spawn = m.first()
				case id["Forest"]:
					s.perms[m.first()].flags |= pfTapped
				}
			}
			if c.sick {
				s.perms[spawn].flags |= pfSick
			}
			var d Decision
			a, ok := offeredAction(s, &d, func(a Action) bool {
				return a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id[card]
			})
			if ok != c.want {
				t.Errorf("%s, PlanFees %v: offered %v, want %v", c.name, plan, ok, c.want)
			}
			if !ok || !c.want {
				continue
			}
			s.Apply(a)
			s.StepInto(&d)
			for i := 0; i < 40 && d.Kind != DkPriority && d.Kind != DkNone; i++ {
				s.Apply(d.Options[0])
				s.StepInto(&d)
			}
			if s.sp != 1 || s.stack[0].card != id[card] || !s.ctrlM[0].has(spawn) || s.perms[spawn].flags&pfTapped == 0 {
				t.Errorf("%s, PlanFees %v: the cast was not made by tapping the Spawn (stack %d, Spawn there %v)", c.name, plan, s.sp, s.ctrlM[0].has(spawn))
			}
		}
	}
}
