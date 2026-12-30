package oracle

import (
	"fmt"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/state"
)

// TestBotMenuCheckFindsPlantedFaults runs the bot menu check over recorded MH3
// games. The games pass, and at the first payments the check compares, the same
// comparison with a planted fault is reported: a wrong result, an answer gorge
// does not offer, and a play missing from the menu.
func TestBotMenuCheckFindsPlantedFaults(t *testing.T) {
	t.Parallel()
	reg := synthReg(t)
	var st BotMenuStats
	planted := map[string]int{}
	for _, name := range []string{"mh3_everything_counter_makes_an_angel", "mh3_ripples_life_after_a_painland", "mh3_satya_price_of_a_token_gone"} {
		r, err := ReadRepro(filepath.Join("testdata", "repro", name+".repro.json"))
		if err != nil {
			t.Fatal(err)
		}
		set := reproSet(t, r.Pool, r)
		m, err := r.Matchup(reg)
		if err != nil {
			t.Fatal(err)
		}
		tbl, _, _, err := set.Matchup(ReproEntries(reg, set, r.Cards[0]), ReproEntries(reg, set, r.Cards[1]))
		if err != nil {
			t.Fatal(err)
		}
		rc := r.RunConfig()
		rc.MaxDecisions = len(r.Actions) + 1
		b := &botMenu{st: &st, seen: map[string]int{}, looked: map[string]int{}}
		rc.Check = func(g *GorgeSide, k Side) *Divergence {
			if g.fr == nil || g.fr.dk != DPriority {
				return nil
			}
			real := k.(*realSide)
			d := real.fork(true).Step()
			for _, a := range d.Options {
				if a.Kind() != ActCast || planted["result"] >= 5 && planted["answer"] >= 3 {
					continue
				}
				ln := b.kernelLine(real, a, nil, true)
				if ln == nil || len(ln.used) == 0 {
					continue
				}
				if why, dv := g.replayByHand(real, a, ln); why != "" || dv != nil {
					continue
				}
				wrong := *ln
				wrong.end.Life[0]++
				why, dv := g.replayByHand(real, a, &wrong)
				if why != "" {
					continue // a payment the check leaves out (improvise, a sacrificed source)
				}
				if dv == nil || dv.Field != "result Life[0]" {
					t.Errorf("a wrong life total after %v is reported as %+v", a, dv)
				}
				planted["result"]++
				if len(ln.answers) > 0 {
					wrong = *ln
					wrong.answers = slices.Clone(ln.answers)
					wrong.answers[0] = Pack(ln.answers[0].Kind(), 250, RefNone, 77)
					if _, dv := g.replayByHand(real, a, &wrong); dv == nil || dv.Field != "answer" {
						t.Errorf("a wrong answer to %v is reported as %+v", a, dv)
					}
					planted["answer"]++
				}
			}
			if dv := b.tappedMenu(g, real, nil); dv != nil {
				if dv.Field != "missing from the bot menu" {
					t.Errorf("an empty bot menu is reported as %+v", dv)
				}
				planted["menu"]++
			}
			return b.decision(g, real)
		}
		side, err := SetSide(set, tbl, rc.Config)(m, r.Seed)
		if err != nil {
			t.Fatal(err)
		}
		if res := Lockstep(m, r.Seed, side, &ScriptPolicy{Actions: r.Actions}, rc); res.Div != nil {
			t.Fatalf("%s: %+v", name, *res.Div)
		}
	}
	if planted["result"] == 0 || planted["answer"] == 0 || planted["menu"] == 0 || st.Menus == 0 || st.Repaid == 0 {
		t.Fatalf("the games reach too little: planted %v, %d added plays, %d other payments, %d menus", planted, st.Added, st.Repaid, st.Menus)
	}
}

// botMenuGame plays a recorded game with b as BotMenuCheck arms it.
func botMenuGame(t *testing.T, name string, b *botMenu) *Divergence {
	t.Helper()
	reg := synthReg(t)
	r, err := ReadRepro(filepath.Join("testdata", "repro", name+".repro.json"))
	if err != nil {
		t.Fatal(err)
	}
	set := reproSet(t, r.Pool, r)
	m, err := r.Matchup(reg)
	if err != nil {
		t.Fatal(err)
	}
	tbl, _, _, err := set.Matchup(ReproEntries(reg, set, r.Cards[0]), ReproEntries(reg, set, r.Cards[1]))
	if err != nil {
		t.Fatal(err)
	}
	b.seen, b.looked = map[string]int{}, map[string]int{}
	rc := r.RunConfig()
	rc.MaxDecisions = len(r.Actions) + 1
	rc = b.arm(rc)
	side, err := SetSide(set, tbl, rc.Config)(m, r.Seed)
	if err != nil {
		t.Fatal(err)
	}
	return Lockstep(m, r.Seed, side, &ScriptPolicy{Actions: r.Actions}, rc).Div
}

// TestBotMenuCheckReportsFaults plays one game through the check as kfuzz arms
// it: clean as it is, with plays that only the bot menu has among those
// compared, and ended by a wrong result and by a question that changes.
func TestBotMenuCheckReportsFaults(t *testing.T) {
	t.Parallel()
	const game = "improvise_medallion_covers_the_credit"
	var st BotMenuStats
	if dv := botMenuGame(t, game, &botMenu{st: &st}); dv != nil {
		t.Fatalf("%+v", *dv)
	}
	if st.Added == 0 || st.Repaid == 0 || st.Menus == 0 || st.CostlyTried == 0 {
		t.Fatalf("%d added plays, %d other payments and %d menus compared, %d missing plays tried", st.Added, st.Repaid, st.Menus, st.CostlyTried)
	}
	dv := botMenuGame(t, game, &botMenu{st: &BotMenuStats{}, spoil: func(ln *kernelLine) { ln.end.Life[1] += 7 }})
	if dv == nil || dv.Field != "result Life[1]" {
		t.Errorf("a wrong life total is reported as %+v", dv)
	}
	// A question that changes, in each of the three places that ask twice.
	for where, detail := range map[string]string{"game": "changed", "menu": "the bot menu: changed", "line": ": changed"} {
		dv := botMenuGame(t, game, &botMenu{st: &BotMenuStats{}, ask: func(r *realSide) string {
			at := "game"
			if r.s.OffersAll(0) {
				if at = "line"; r.d.Kind == dirac.DkPriority {
					at = "menu"
				}
			}
			if at == where {
				return "changed"
			}
			return ""
		}})
		if dv == nil || dv.Field != "asked again" || !strings.HasSuffix(dv.Detail, detail) || where == "line" && !strings.Contains(dv.Detail, "after") {
			t.Errorf("%s: a question that changes is reported as %+v", where, dv)
		}
	}
}

// TestMaterial: a wrong result is reported, not left out as a payment that
// tapping by hand cannot make, whichever source paid.
func TestMaterial(t *testing.T) {
	t.Parallel()
	for diff, want := range map[string]bool{
		"Pool[0][1]: ref=1 kernel=0":                                       false,
		"Cards[3].Pos: ref=1 kernel=0":                                     false,
		fmt.Sprintf("Cards[3].Flags: ref=%d kernel=0", FTapped):            false,
		fmt.Sprintf("Cards[3].Flags: ref=%d kernel=0", FTapped|FTapped<<1): true,
		"Life[0]: ref=20 kernel=19":                                        true,
		"Cards[3].Zone: ref=1 kernel=2":                                    true,
	} {
		if got := material([]string{"Pool[0][0]: ref=1 kernel=0", diff}); got != want {
			t.Errorf("material(%q) = %v", diff, got)
		}
	}
}

// TestActivateMana: a mana ability the bots are offered as a play counts as made only when gorge makes exactly that ability.
// The recorded game ends with Arena of Glory (its exert is ability 1) and a Mountain untapped.
func TestActivateMana(t *testing.T) {
	t.Parallel()
	reg := synthReg(t)
	r, err := ReadRepro(filepath.Join("testdata", "repro", "arena_of_glory_exert_by_hand.repro.json"))
	if err != nil {
		t.Fatal(err)
	}
	set := reproSet(t, r.Pool, r)
	m, err := r.Matchup(reg)
	if err != nil {
		t.Fatal(err)
	}
	tbl, _, _, err := set.Matchup(ReproEntries(reg, set, r.Cards[0]), ReproEntries(reg, set, r.Cards[1]))
	if err != nil {
		t.Fatal(err)
	}
	rc := r.RunConfig()
	rc.MaxDecisions = len(r.Actions) + 1
	looked := 0
	rc.Check = func(g *GorgeSide, _ Side) *Divergence {
		if g.fr == nil || g.fr.dk != DPriority {
			return nil
		}
		var arena, mountain state.ObjID
		var ref Ref
		for id := range g.manaSources() {
			switch g.E.G.Obj(id).Face().Name {
			case "Arena of Glory":
				arena, ref = id, g.id.ref(g.E.G, id)
			case "Mountain":
				mountain = id
			}
		}
		if arena == 0 || mountain == 0 {
			return nil
		}
		looked++
		exert, plain := Pack(ActActivate, ref, RefNone, 1), Pack(ActActivate, ref, RefNone, 0)
		if g.probe().activateMana(exert) {
			t.Error("made the exert with nothing to pay its {R}: gorge offers only the plain mana")
		}
		budget, foreign, paid := 10, "", false
		g.tapByHand([]state.ObjID{mountain}, nil, &budget, func(c *GorgeSide) bool {
			n := c.probe()
			paid = n.activateMana(exert) && n.E.G.Obj(arena).ExertedThisTurn
			if n = c.probe(); !n.activateMana(plain) || n.E.G.Obj(arena).ExertedThisTurn {
				t.Error("the plain mana ability isn't made as itself")
			}
			return false
		}, &foreign)
		if !paid {
			t.Error("the Mountain's {R} floats and the exert isn't made")
		}
		return nil
	}
	side, err := SetSide(set, tbl, rc.Config)(m, r.Seed)
	if err != nil {
		t.Fatal(err)
	}
	if res := Lockstep(m, r.Seed, side, &ScriptPolicy{Actions: r.Actions}, rc); res.Div != nil {
		t.Fatalf("%+v", *res.Div)
	}
	if looked == 0 {
		t.Fatal("the game never has both lands untapped")
	}
}

// TestBotMenuFalseAlarms plays recorded games up to a position where the check once reported a fault of its own: a mode numbered
// otherwise by gorge (Kozilek's Command), a payment reachable with less energy (Molten Gatekeeper), a card with two flashback costs
// (Inspiration from Beyond), a play both engines had just reversed (Eaten Alive), and an Eldrazi Spawn that the play targets and
// then sacrifices for its mana (CR 601.2c before 601.2g). In one, a bestowed cast with retrace, the fault was gorge's: it lacked it.
// Most of the others are payments Phyrexian Tower's sacrifice has a part in: its trigger waits until the
// play is made (CR 603.3). In Strength of the Harvest's the fault was the kernel's: a bestowed Aura became a creature, and a target,
// in the middle of the payment.
// Kappa Cannoneer's was the kernel's too: with an artifact tapped for nothing, a copy of the position lost the emerge sacrifice.
// So were Furnace Hellkite's (state-based actions in the middle of a payment) and those of the Nyxborn Hydra with a convoked Spawn (the
// Spawn made mana for X as well).
// They are positions of the bots' surface, not games for the pool replays, so they have a folder of their own.
func TestBotMenuFalseAlarms(t *testing.T) {
	t.Parallel()
	reg := synthReg(t)
	for name, card := range map[string]string{
		"botmenu_kozileks_command_modes":                             "Kozilek's Command",
		"botmenu_gatekeeper_energy":                                  "Molten Gatekeeper",
		"botmenu_two_flashbacks":                                     "Inspiration from Beyond",
		"botmenu_eaten_alive_just_undone":                            "",
		"botmenu_hydra_targets_the_spawn_that_pays":                  "Nyxborn Hydra",
		"botmenu_command_targets_the_spawn_that_pays":                "Kozilek's Command",
		"botmenu_commander_targets_the_spawn_that_pays":              "Spawn-Gang Commander",
		"botmenu_hydra_bestowed_with_retrace":                        "Nyxborn Hydra",
		"botmenu_vault_paid_by_a_tower_sacrifice":                    "Spymaster's Vault",
		"botmenu_rebirth_targets_what_the_tower_took":                "Pyretic Rebirth",
		"botmenu_seer_paid_by_a_token_of_the_payment":                "Thought-Knot Seer",
		"botmenu_quest_after_the_tower_took_a_persisting_creature":   "Quest for the Necropolis",
		"botmenu_azlask_paid_by_a_tapped_creature":                   "Azlask, the Swelling Scourge",
		"botmenu_teachings_hybrid_pips_paid_by_the_tower":            "Waterlogged Teachings",
		"botmenu_deluge_x_paid_by_the_tower":                         "Toxic Deluge",
		"botmenu_grace_on_the_spirit_the_payment_freed":              "Glasswing Grace",
		"botmenu_quest_after_the_tower_took_a_modular_creature":      "Quest for the Necropolis",
		"botmenu_grace_paid_by_a_tower_sacrifice":                    "Glasswing Grace",
		"botmenu_harvest_beside_a_bestowed_spawn":                    "Strength of the Harvest",
		"botmenu_consign_paid_by_a_tapped_spawn":                     "Consign to Memory",
		"botmenu_phlage_escaped_with_a_spawn_tapped":                 "Phlage, Titan of Fire's Fury",
		"botmenu_glyph_bestowed_by_a_tapped_spawn":                   "Glyph Elemental",
		"botmenu_bolt_replicated_by_a_tapped_spawn":                  "Reiterating Bolt",
		"botmenu_vampire_emerged_with_six":                           "Dreamdrinker Vampire",
		"botmenu_oozewagg_paid_by_an_island_before_omo_goes":         "Temperamental Oozewagg",
		"botmenu_crabomination_emerged_by_what_the_tower_took":       "Crabomination",
		"botmenu_ulalek_improvised_beside_two_colour_lands":          "Ulalek, Fused Atrocity",
		"botmenu_assault_orders_a_chrysalis_twice_triggered":         "Horrific Assault",
		"botmenu_kappa_emerged_after_a_tap_for_nothing":              "Kappa Cannoneer",
		"botmenu_imskir_sacrificed_to_the_tower_for_its_own_ability": "Imskir Iron-Eater",
		"botmenu_pyretic_rebirth_on_omo_sacrificed_for_mana":         "Pyretic Rebirth",
		"botmenu_six_sacrificed_for_a_retrace_cast":                  "Furnace Hellkite",
		"botmenu_hydra_bestowed_with_a_convoked_spawn":               "Nyxborn Hydra",
	} {
		t.Run(name, func(t *testing.T) {
			t.Parallel()
			r, err := ReadRepro(filepath.Join("testdata", "botmenu", name+".repro.json"))
			if err != nil {
				t.Fatal(err)
			}
			set := reproSet(t, r.Pool, r)
			m, err := r.Matchup(reg)
			if err != nil {
				t.Fatal(err)
			}
			tbl, _, _, err := set.Matchup(ReproEntries(reg, set, r.Cards[0]), ReproEntries(reg, set, r.Cards[1]))
			if err != nil {
				t.Fatal(err)
			}
			b := &botMenu{st: &BotMenuStats{}, seen: map[string]int{}, looked: map[string]int{}}
			rc := r.RunConfig()
			rc.MaxDecisions = len(r.Actions) + 1
			rc.AcceptPayments = card == "Nyxborn Hydra" && strings.HasSuffix(name, "convoked_spawn") // the narrow menu lacks the play (CauseMenu)
			tries := 40
			if card == "Furnace Hellkite" {
				tries = 6 // each takes seconds
			}
			n, compared := 0, 0
			rc.Check = func(g *GorgeSide, k Side) *Divergence {
				if n++; n < len(r.Actions) || g.fr == nil || g.fr.dk != DPriority {
					return nil
				}
				real := k.(*realSide)
				d := real.fork(true).Step()
				for range tries {
					if card == "" {
						held := 0
						for o := range real.kp.NObj {
							if real.s.HeldOut(dirac.Obj(o)) {
								held++
							}
						}
						after := real.fork(true)
						for range 4 { // both pass, and the step moves on: something happened
							after.Apply(after.Step().Options[0])
						}
						for o := range real.kp.NObj {
							if after.s.HeldOut(dirac.Obj(o)) {
								t.Fatal("a play is still held out in a later step")
							}
						}
						if held != 1 {
							t.Fatalf("%d plays are held out, want Eaten Alive alone", held)
						}
						if dv := b.tappedMenu(g, real, d.Options); dv != nil {
							return dv
						}
						compared++
						continue
					}
					for _, a := range d.Options {
						if id, ok := g.object(a.Src()); !ok || g.E.G.Obj(id).Face().Name != card {
							continue
						}
						ln := b.kernelLine(real, a, nil, true)
						if ln == nil {
							continue
						}
						if ln.again != "" {
							t.Fatalf("a copy of the position asks another question after %v: %s", g.named(ln.answers), ln.again)
						}
						why, dv := g.replayByHand(real, a, ln)
						if dv != nil {
							return dv
						}
						if why == "" {
							compared++
						}
					}
				}
				return nil
			}
			side, err := SetSide(set, tbl, rc.Config)(m, r.Seed)
			if err != nil {
				t.Fatal(err)
			}
			pol := &ScriptPolicy{Actions: r.Actions}
			if res := Lockstep(m, r.Seed, side, pol, rc); res.Div != nil {
				t.Fatalf("%+v", *res.Div)
			}
			if pol.Skipped != 0 {
				t.Fatalf("replay skipped %d of %d recorded actions: its game path has drifted", pol.Skipped, len(r.Actions))
			}
			if compared == 0 {
				t.Fatal("nothing was compared")
			}
		})
	}
}

// TestPayerDiesPaying: two Barbarian Rings pay for a spell of a player at 2 life. gorge taps them before the cast and
// the player has lost there, the kernel inside it: one result (CR 704.3), no divergence.
func TestPayerDiesPaying(t *testing.T) {
	t.Parallel()
	r, err := ReadRepro(filepath.Join("testdata", "repro", "payer_dies_from_their_own_lands.repro.json"))
	if err != nil {
		t.Fatal(err)
	}
	res := replayServedValue(t, synthReg(t), reproSet(t, r.Pool, r), r)
	if res.Div != nil || !res.Over {
		t.Fatalf("over %v, %v", res.Over, res.Div)
	}
}

// TestRehearsalGames plays games in which the MH3 rehearsal found the engines apart, and 30 decisions more. Each file says what it
// shows.
func TestRehearsalGames(t *testing.T) {
	t.Parallel()
	reg := synthReg(t)
	files, err := filepath.Glob(filepath.Join("testdata", "rehearsal", "*.repro.json"))
	if err != nil || len(files) == 0 {
		t.Fatal("no recordings", err)
	}
	for _, f := range files {
		t.Run(strings.TrimSuffix(filepath.Base(f), ".repro.json"), func(t *testing.T) {
			t.Parallel()
			r, err := ReadRepro(f)
			if err != nil {
				t.Fatal(err)
			}
			set := reproSet(t, r.Pool, r)
			m, err := r.Matchup(reg)
			if err != nil {
				t.Fatal(err)
			}
			tbl, _, _, err := set.Matchup(ReproEntries(reg, set, r.Cards[0]), ReproEntries(reg, set, r.Cards[1]))
			if err != nil {
				t.Fatal(err)
			}
			rc := r.RunConfig()
			rc.MaxDecisions = len(r.Actions) + 30
			side, err := SetSide(set, tbl, rc.Config)(m, r.Seed)
			if err != nil {
				t.Fatal(err)
			}
			pol := &ScriptPolicy{Actions: r.Actions}
			res := Lockstep(m, r.Seed, side, pol, rc)
			if res.Div != nil {
				t.Fatalf("%+v", *res.Div)
			}
			if pol.Skipped != 0 {
				t.Fatalf("replay skipped %d of %d recorded actions: its game path has drifted", pol.Skipped, len(r.Actions))
			}
			if res.Decisions < len(r.Actions) {
				t.Fatalf("the game stops after %d of %d decisions", res.Decisions, len(r.Actions))
			}
		})
	}
}

// TestTappedMenuFreedEmerge: an emerge that needs a bestowed creature freed by sacrificing the Eldrazi Spawn it enchants is
// reported by the hand-tapped menu when the bots lack it, and only then.
func TestTappedMenuFreedEmerge(t *testing.T) {
	if isolate(t) {
		return
	}
	r, err := ReadRepro(filepath.Join("testdata", "rehearsal", "rehearsal_emerge_with_a_freed_hydra.repro.json"))
	if err != nil {
		t.Fatal(err)
	}
	set := reproSet(t, r.Pool, r)
	reg := synthReg(t)
	m, err := r.Matchup(reg)
	if err != nil {
		t.Fatal(err)
	}
	tbl, _, _, err := set.Matchup(ReproEntries(reg, set, r.Cards[0]), ReproEntries(reg, set, r.Cards[1]))
	if err != nil {
		t.Fatal(err)
	}
	var st BotMenuStats
	b := &botMenu{st: &st, seen: map[string]int{}, looked: map[string]int{}}
	menus, missing := 0, 0
	rc := r.RunConfig()
	rc.MaxDecisions = len(r.Actions) + 1
	rc.Check = func(g *GorgeSide, k Side) *Divergence {
		if g.fr == nil || g.fr.dk != DPriority || len(attachedCreatures(g)) == 0 {
			return nil
		}
		for _, off := range []bool{false, true} {
			dirac.DebugNoEmergeFreed = off
			real := k.(*realSide)
			menu := real.fork(true).Step().Options
			for range 8 {
				menus++
				dv := b.tappedMenu(g, real, menu)
				switch {
				case dv != nil && !off:
					t.Errorf("a false alarm: %s", dv.Detail)
				case dv != nil && !strings.Contains(dv.Detail, "Twisted Riddlekeeper"):
					t.Errorf("another play: %s", dv.Detail)
				case dv != nil:
					missing++
				}
			}
		}
		dirac.DebugNoEmergeFreed = false
		return nil
	}
	side, err := SetSide(set, tbl, rc.Config)(m, r.Seed)
	if err != nil {
		t.Fatal(err)
	}
	res := Lockstep(m, r.Seed, side, &ScriptPolicy{Actions: r.Actions}, rc)
	if res.Div != nil || missing == 0 {
		t.Fatalf("%v: missing in %d of %d menus", res.Div, missing, menus)
	}
	t.Logf("missing in %d of %d menus; %v", missing, menus, st.Skipped)
}
