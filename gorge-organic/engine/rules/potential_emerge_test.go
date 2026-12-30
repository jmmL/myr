package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
)

// emergePotential is the potential plan of id's "emerged" cast, or false when the planner lists none.
func emergePotential(t *testing.T, e *Engine, id state.ObjID) (PotentialPlan, bool) {
	t.Helper()
	for _, pp := range e.PotentialPaymentPlans(0) {
		if pp.Action.Kind == "cast" && pp.Action.Obj == id && pp.Action.Mode == "emerged" {
			return pp, true
		}
	}
	return PotentialPlan{}, false
}

// TestPotentialPlansPriceEmerge: the Emerge cast (CR 702.119a) is planned from
// the untapped lands like any other cast mode. Before the "emerged" row in
// potentialModeBaseCost the planner answered "shape", so a player paying from
// its lands (the autopay surface) never emerged: Twisted Riddlekeeper,
// Herigast and Crabomination were offered it only from a floating pool (exp
// 281). The row prices the emerge cost less the largest mana value among the
// creatures the caster could sacrifice (the cheapest reduced cost; the
// sacrifice ask then offers every candidate the witness still pays).
func TestPotentialPlansPriceEmerge(t *testing.T) {
	t.Parallel()
	board := func(t *testing.T, sacName string, lands ...string) (*Engine, state.ObjID, state.ObjID) {
		e := handEngine(t, corpusCard(t, "Twisted Riddlekeeper"))
		id := e.G.Zone(state.ZHand, 0)[0]
		for _, l := range lands {
			putOnBattlefield(t, e, 0, corpusCard(t, l))
		}
		sac := putOnBattlefield(t, e, 0, corpusCard(t, sacName))
		return e, id, sac
	}
	// {5}{C}{U} less Hill Giant's 4 is {1}{C}{U}: Wastes, Island, Island.
	t.Run("lands pay the reduced cost", func(t *testing.T) {
		e, id, sac := board(t, "Hill Giant", "Wastes", "Island", "Island")
		pp, ok := emergePotential(t, e, id)
		if !ok {
			t.Fatalf("no potential emerged cast: %+v", e.PotentialPaymentPlans(0))
		}
		if pp.Reason != "" || pp.Plan == nil {
			t.Fatalf("emerged cast: reason %q detail %q plan %v, want a witness", pp.Reason, pp.Detail, pp.Plan)
		}
		// Lower the witness the way the autopay surface does: float its
		// mana, then the real walk offers the emerged cast and the
		// sacrifice ask offers Hill Giant.
		for _, a := range pp.Plan.Activations {
			floatFrom(t, e, a.Source)
		}
		d := paymentPlanReask(t, e)
		opt := -1
		for _, o := range d.Options {
			if o.Kind == "cast" && o.Obj == id && o.Mode == "emerged" {
				opt = o.Index
			}
		}
		if opt < 0 {
			t.Fatalf("pool %v: the real walk offers no emerged cast after the witness: %+v", e.G.Players[0].Pool, d.Options)
		}
		if err := e.Submit(decision.Intent{Seq: d.Seq, Player: d.Player, Choices: []int{opt}}); err != nil {
			t.Fatalf("emerged cast: %v", err)
		}
		paymentPlanChooseObj(t, e, sac)
	})
	// Without the {C} source the reduced cost is unpayable.
	t.Run("no colorless source", func(t *testing.T) {
		e, id, _ := board(t, "Hill Giant", "Island", "Island", "Island")
		if pp, ok := emergePotential(t, e, id); ok && pp.Plan != nil {
			t.Fatalf("emerged cast planned without a {C} source: %+v", pp)
		}
	})
	// A prototyped creature reduces by its prototype cost's mana value (CR
	// 718.3b): Frogmyr Enforcer prototyped ({3}{R}) is 4, not its printed 7,
	// so the emerge costs {1}{C}{U} and two lands do not pay it.
	t.Run("prototyped sacrifice", func(t *testing.T) {
		e, id, sac := board(t, "Frogmyr Enforcer", "Wastes", "Island")
		e.G.Obj(sac).CastFlags |= state.FlagPrototype
		if mv := state.ManaValue(e.G, e.G.Obj(sac)); mv != 4 {
			t.Fatalf("precondition: prototyped Frogmyr Enforcer mana value %d, want 4", mv)
		}
		if pp, ok := emergePotential(t, e, id); ok && pp.Plan != nil {
			t.Fatalf("emerged cast planned at {C}{U} for a prototyped sacrifice: %+v", pp)
		}
		putOnBattlefield(t, e, 0, corpusCard(t, "Island"))
		if pp, ok := emergePotential(t, e, id); !ok || pp.Plan == nil {
			t.Fatalf("emerged cast not planned at {1}{C}{U} from three lands: %+v", pp)
		}
	})
	// A two-drop leaves {3}{C}{U}: three lands are not enough.
	t.Run("small sacrifice", func(t *testing.T) {
		e, id, _ := board(t, "Grizzly Bears", "Wastes", "Island", "Island")
		if pp, ok := emergePotential(t, e, id); ok && pp.Plan != nil {
			t.Fatalf("emerged cast planned at {3}{C}{U} from three lands: %+v", pp)
		}
	})
}

// TestPotentialPlansPriceEmergeUnderImprovise: a granted improvise does not
// withhold the planned emerge cast (CR 702.119a, 702.126a). The emerge cost is
// planned without the artifacts, which the cast then announces; before, the
// planner answered "cost:credit" and Archway of Innovation's activation took
// the emerge cast away until its mana was floating.
func TestPotentialPlansPriceEmergeUnderImprovise(t *testing.T) {
	t.Parallel()
	for _, tc := range []struct {
		name  string
		lands []string
		want  bool
	}{
		{"lands pay it", []string{"Wastes", "Island", "Island"}, true},
		{"only the artifacts could", []string{"Wastes", "Island"}, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			e := handEngine(t, corpusCard(t, "Twisted Riddlekeeper"))
			id := e.G.Zone(state.ZHand, 0)[0]
			for _, l := range tc.lands {
				putOnBattlefield(t, e, 0, corpusCard(t, l))
			}
			putOnBattlefield(t, e, 0, corpusCard(t, "Hill Giant"))
			putOnBattlefield(t, e, 0, corpusCard(t, "Ornithopter"))
			onBoardCard(t, e, 0, corpusCard(t, "Inspiring Statuary")) // grants improvise
			if !e.hasCastImprovise(id) {
				t.Fatal("precondition: the card in hand has no improvise")
			}
			pp, ok := emergePotential(t, e, id)
			if got := ok && pp.Plan != nil; got != tc.want {
				t.Fatalf("emerged cast planned = %v, want %v: %+v", got, tc.want, pp)
			}
		})
	}
}

// TestPotentialPlansPriceEmergeUnderDelve: Teval, Arbiter of Virtue grants
// delve. The emerge cast still finds its script through a land the planner does
// not price (Skycloud Expanse's {1} fee), and a cast only the graveyard could
// pay for (CR 702.66a) is unknown, never proven unpayable.
func TestPotentialPlansPriceEmergeUnderDelve(t *testing.T) {
	t.Parallel()
	for _, tc := range []struct {
		name, card, reason string
		board              []string
		graveyard          int
		script             bool
	}{
		{name: "script through a filter land", card: "Twisted Riddlekeeper", board: []string{"Wastes", "Wastes", "Skycloud Expanse"}, script: true},
		{name: "only delve could pay", card: "Decimator of the Provinces", board: []string{"Forest", "Forest", "Forest"}, graveyard: 1, reason: "unsupported"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			e := handEngine(t, corpusCard(t, tc.card))
			id := e.G.Zone(state.ZHand, 0)[0]
			for _, n := range append([]string{"Teval, Arbiter of Virtue"}, tc.board...) {
				onBoardCard(t, e, 0, corpusCard(t, n))
			}
			for range tc.graveyard {
				o := e.G.AddObject(corpusCard(t, "Forest"), 0)
				o.Zone = state.ZGraveyard
				e.G.SetZone(state.ZGraveyard, 0, append(e.G.Zone(state.ZGraveyard, 0), o.ID))
			}
			if !e.hasCastDelve(id, false) {
				t.Fatal("precondition: the card in hand has no delve")
			}
			ppPriority(t, e) // the prefix search clones a game at a priority decision
			pp, ok := emergePotential(t, e, id)
			if !ok || (len(pp.Script) != 0) != tc.script || pp.Reason != tc.reason {
				t.Fatalf("listed %v, plan %+v; want script %v, reason %q", ok, pp, tc.script, tc.reason)
			}
		})
	}
}

// TestEmergeUnderDelvePlayScript: the seat's own script search does not call
// an emerge cast unpayable when the plan misses it and delve pays. Three
// Forests and two graveyard cards pay Decimator of the Provinces, and the
// Skycloud Expanse is what sends the search to the uncensused sources first.
func TestEmergeUnderDelvePlayScript(t *testing.T) {
	t.Parallel()
	e := handEngine(t, corpusCard(t, "Decimator of the Provinces"))
	id := e.G.Zone(state.ZHand, 0)[0]
	for _, n := range []string{"Teval, Arbiter of Virtue", "Forest", "Forest", "Forest", "Skycloud Expanse"} {
		onBoardCard(t, e, 0, corpusCard(t, n))
	}
	for range 2 {
		o := e.G.AddObject(corpusCard(t, "Forest"), 0)
		o.Zone = state.ZGraveyard
		e.G.SetZone(state.ZGraveyard, 0, append(e.G.Zone(state.ZGraveyard, 0), o.ID))
	}
	ppPriority(t, e)
	script, reason := e.PotentialPlayScript(0, decision.PotentialAction{Kind: "cast", Obj: id, Mode: "emerged"}, 2000)
	if reason != "" || len(script) == 0 {
		t.Fatalf("script of %d steps, reason %q; want a script", len(script), reason)
	}
}
