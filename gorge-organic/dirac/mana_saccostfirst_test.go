package dirac

import (
	"fmt"
	"sort"
	"strings"
	"testing"
)

// castEnds plays card of player 0's every way c1's menu and the questions after it allow, a mana source offered as a play of its own
// included, and returns how each complete play left the player: what left the battlefield, life and energy. Nothing may be taken back.
func castEnds(t *testing.T, board, hand, grave []string, card string, kind ActionKind, life int16, energy uint8) map[string]bool {
	t.Helper()
	cfg := PlayAllConfig()
	cfg.NoElide = true
	sc, id := offerScen(t, cfg, board, hand, grave)
	s := sc.s
	readySources(s)
	s.pl[0].life, s.g.energy[0] = life, energy
	s.BotMenu()
	was := map[Obj]string{}
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		o := s.perms[m.first()].obj
		was[o] = s.k().t.Cards[s.objs[o].card].Name
	}
	got := map[string]bool{}
	var play func(s *State, a Action, sp uint16)
	menu := func(s *State, tower bool) {
		var d Decision
		s.StepInto(&d)
		opts := append([]Action(nil), d.Options[:d.N]...)
		for _, a := range opts {
			c := s.objs[Obj(a.Source())].card
			if a.Kind() == kind && c == id[card] {
				play(s, a, s.sp)
			} else if tower && a.Kind() == AkActivate && s.k().t.Cards[c].Name == "Phyrexian Tower" {
				w := new(State)
				w.CopyFrom(s)
				w.Apply(a)
				for w.StepInto(&d); d.Kind != DkPriority; w.StepInto(&d) {
					w.Apply(d.Options[0])
				}
				for _, b := range append([]Action(nil), d.Options[:d.N]...) {
					if b.Kind() == kind && w.objs[Obj(b.Source())].card == id[card] {
						play(w, b, w.sp)
					}
				}
			}
		}
	}
	undos := s.undos
	play = func(s *State, a Action, sp uint16) {
		w := new(State)
		w.CopyFrom(s)
		w.Apply(a)
		var d Decision
		w.StepInto(&d)
		switch {
		case w.undos != undos:
			t.Errorf("%s on %v: a play was taken back", card, board)
		case d.Kind == DkNone || d.Kind == DkPriority || d.Player != 0:
			var gone []string
			for o, n := range was {
				if w.objs[o].slot == NoSlot || w.perms[w.objs[o].slot].obj != o {
					gone = append(gone, strings.TrimSuffix(n, " Token"))
				}
			}
			sort.Strings(gone)
			got[fmt.Sprintf("%s; %d life %d energy", strings.Join(gone, "+"), w.pl[0].life, w.g.energy[0])] = true
		default:
			for _, b := range append([]Action(nil), d.Options[:d.N]...) {
				play(w, b, sp)
			}
		}
	}
	menu(s, true)
	return got
}

// TestPaymentsBothWays: each board has a payment c1's menu left out, and with its switch leaves out again. A sacrifice in the cost is
// chosen freely among what the mana leaves (CR 601.2b, 601.2g, 601.2h), and a pip that 2 life
// may pay may also be paid with mana (CR 107.4f).
func TestPaymentsBothWays(t *testing.T) {
	const solar, stone, krrik, insight = "Solar Transformer", "Worn Powerstone", "K'rrik, Son of Yawgmoth", "Eviscerator's Insight"
	for _, tc := range []struct {
		name        string
		card        string
		kind        ActionKind
		board       []string
		hand, grave []string
		life        int16
		energy      uint8
		off         *bool
		want        string // was missing
		also        string // was offered before too
	}{
		{"Insight", insight, AkCast, []string{"Forest", solar, offerTreasure}, []string{insight}, nil, 20, 2, &DebugSacCostLate,
			offerTreasure + "; 20 life 1 energy", solar + "+" + offerTreasure + "; 20 life 2 energy"},
		{"Insight's flashback", insight, AkCast, []string{"Forest", "Forest", "Forest", "Forest", solar, offerTreasure}, nil, []string{insight}, 20, 2, &DebugSacCostLate,
			offerTreasure + "; 20 life 1 energy", solar + "+" + offerTreasure + "; 20 life 2 energy"},
		{"an ability", "Imskir Iron-Eater", AkActivate, []string{"Imskir Iron-Eater", "Forest", stone, solar, offerTreasure}, nil, nil, 20, 2, &DebugSacCostLate,
			offerTreasure + "; 20 life 1 energy", solar + "+" + offerTreasure + "; 20 life 2 energy"},
		{"a creature for the Tower's {B}{B}", insight, AkCast, []string{"Phyrexian Tower", solar, offerTreasure, "Llanowar Elves"}, []string{insight}, nil, 20, 0, &DebugNoSacSoloSpares,
			"Llanowar Elves+" + solar + "; 20 life 0 energy", solar + "+" + offerTreasure + "; 20 life 0 energy"},
		{"X beside K'rrik", "Toxic Deluge", AkCast, []string{solar, stone, krrik}, []string{"Toxic Deluge"}, nil, 5, 2, &DebugXLifeNoEnergy,
			"; 1 life 1 energy", "; 2 life 1 energy"},
		{"the first and last candidates pay", insight, AkCast, []string{offerTreasure, krrik, offerSpawn}, []string{insight}, nil, 20, 0, &DebugSacCostTwoTries,
			krrik + "+" + offerSpawn + "+" + offerTreasure + "; 20 life 0 energy", offerSpawn + "+" + offerTreasure + "; 18 life 0 energy"},
		{"Spawn-Gang Commander", "Spawn-Gang Commander", AkActivate, []string{"Spawn-Gang Commander", "Path of Annihilation", "Eldrazi Repurposer", offerSpawn, offerSpawn}, nil, nil, 20, 0, &DebugSacCostLate,
			offerSpawn + "+" + offerSpawn + "; 20 life 0 energy", "Eldrazi Repurposer+" + offerSpawn + "+" + offerSpawn + "; 20 life 0 energy"},
		{"Wight beside K'rrik", "Wight of the Reliquary", AkCast, []string{solar, solar, krrik}, []string{"Wight of the Reliquary"}, nil, 20, 2, &DebugPhyPlainTaps,
			"; 20 life 0 energy", "; 18 life 1 energy"},
		{"cycling beside K'rrik", "Twisted Landscape", AkActivate, []string{solar, solar, "Forest", krrik}, []string{"Twisted Landscape"}, nil, 20, 2, &DebugPhyPlainTaps,
			"; 20 life 0 energy", "; 18 life 1 energy"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if DebugSolver {
				// The solver asks for the sacrifice first and then which payment; the switches are the old way's. An end that gives up more
				// than another for nothing it does not offer.
				if got := castEnds(t, tc.board, tc.hand, tc.grave, tc.card, tc.kind, tc.life, tc.energy); !got[tc.want] {
					t.Errorf("the solver: %v; %q is missing", got, tc.want)
				}
				return
			}
			defer func() { *tc.off = false }()
			for _, off := range []bool{false, true} {
				*tc.off = off
				got := castEnds(t, tc.board, tc.hand, tc.grave, tc.card, tc.kind, tc.life, tc.energy)
				if got[tc.want] == off || !got[tc.also] {
					t.Errorf("switch %v: %v; %q wants %v, %q true", off, got, tc.want, !off, tc.also)
				}
			}
		})
	}
}

// TestSacCostLateAgainstGorge: gorge asks for the sacrifice after the mana, and so does dirac where the two are compared.
func TestSacCostLateAgainstGorge(t *testing.T) {
	cfg := PlayAllConfig()
	cfg.PlanFees = false
	sc, id := offerScen(t, cfg, []string{"Forest", "Solar Transformer", offerTreasure}, []string{"Eviscerator's Insight"}, nil)
	readySources(sc.s)
	a, ok := playAt(sc.s, id["Eviscerator's Insight"], AkCast)
	if !ok {
		t.Fatal("not offered")
	}
	var d Decision
	sc.s.Apply(a)
	if sc.s.StepInto(&d); sc.s.buildLive() && sc.s.bld().sacCost == sacCostAsk {
		t.Error("the sacrifice is asked before the mana")
	}
}

// TestSacCostPaysOnce: the creature chosen as the cost's sacrifice is not Phyrexian Tower's too (CR 601.2h). A Spawn, two Treasures and
// the Tower's {B}{B} would be five mana for the flashback {4}{B}, but the Spawn is the only creature.
func TestSacCostPaysOnce(t *testing.T) {
	for k := range castEnds(t, []string{"Phyrexian Tower", offerTreasure, "Solar Transformer", offerTreasure, offerSpawn}, nil, []string{"Eviscerator's Insight"},
		"Eviscerator's Insight", AkCast, 20, 0) {
		if !strings.Contains(k, "Solar Transformer") {
			t.Errorf("%s: the Transformer is still there, so something paid twice", k)
		}
	}
}

// TestSacCostBesideTower: K'rrik, Son of Yawgmoth goes to Phyrexian Tower for {B}{B} after the flashback's {B} was announced as 2 life, and
// Hungry Ghoul is the cost's sacrifice; or the other way round (CR 601.2b, 601.2g).
func TestSacCostBesideTower(t *testing.T) {
	const insight = "Eviscerator's Insight"
	if DebugSolver {
		t.Skip("the order of the old way's questions; the solver plays the one end there is (all four permanents gone, 2 life paid)")
	}
	cfg := PlayAllConfig()
	cfg.NoElide = true
	sc, id := offerScen(t, cfg, []string{"K'rrik, Son of Yawgmoth", "Phyrexian Tower", offerTreasure, "Hungry Ghoul", offerTreasure}, nil, []string{insight})
	readySources(sc.s)
	sc.s.BotMenu()
	defer func() { DebugSacCostPromised, DebugSacCostTwoTries = false, false }()
	for _, off := range []bool{false, true} {
		DebugSacCostPromised, DebugSacCostTwoTries = off, off // either alone finds it
		s := new(State)
		s.CopyFrom(sc.s)
		a, ok := playAt(s, id[insight], AkCast)
		if !ok {
			t.Fatal("not offered")
		}
		s.Apply(a)
		var d Decision
		s.StepInto(&d)
		if both := d.Sub == ChCostSacrifice && d.N == 2; both == off {
			t.Errorf("switch %v: the Tower's creature is asked with %d answers", off, d.N)
		}
	}
}

// TestSacCostUnderImprovise: a cast that artifacts tap for (Archway of Innovation) keeps the sacrifice after the mana. Forest and Treasure
// pay for Eviscerator's Insight, and the Spawn is the sacrifice (CR 601.2h, 702.126a).
func TestSacCostUnderImprovise(t *testing.T) {
	const insight, archway = "Eviscerator's Insight", "Archway of Innovation"
	cfg := PlayAllConfig()
	cfg.NoElide = true
	sc, id := offerScen(t, cfg, []string{offerTreasure, "Forest", offerSpawn, "Island", archway}, []string{insight}, nil)
	s := sc.s
	readySources(s)
	s.BotMenu()
	if a, ok := playAt(s, id[archway], AkActivate); !ok || !finishPlay(s, a) {
		t.Fatal("the Archway can't be used")
	}
	if a, ok := playAt(s, id[insight], AkCast); !ok || !finishPlay(s, a) {
		t.Errorf("offered %v; or taken back", ok)
	}
}

// TestTowerBesideFaceDownEmergeCard: turning Twisted Riddlekeeper up sacrifices nothing, though its emerge cost does. Whether Phyrexian
// Tower frees a sacrifice was asked of it, which read the menu after it, which asked again: this never ended.
func TestTowerBesideFaceDownEmergeCard(t *testing.T) {
	cfg := PlayAllConfig()
	cfg.NoElide = true
	sc, _ := offerScen(t, cfg, []string{"Guardian of the Forgotten", "Phyrexian Tower", "Mountain", "Mountain", "Mountain", "Island", "Island", "Island"},
		[]string{"Twisted Riddlekeeper"}, nil)
	s := sc.s
	readySources(s)
	o := s.pl[0].hand[0]
	s.detach(o)
	s.markFaceDown(s.enterFaceDown(sc.k, o, 0, 1), false)
	var d Decision
	if s.StepInto(&d); d.Kind != DkPriority || !hasOption(&d, MakeAction(AkPass, 0, 0, 0)) {
		t.Errorf("no menu: %v", d.Kind)
	}
}
