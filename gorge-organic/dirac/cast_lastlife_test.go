package dirac

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// readySources untaps what player 0 controls, and nothing is summoning sick.
func readySources(s *State) {
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		s.perms[m.first()].flags &^= pfTapped | pfSick
	}
}

// TestLastLifeIsNoOffer: c1's menu lists no play whose payment takes the last life while mana is still owed, a kicked cast
// included: the payment stops there and the play is taken back.
func TestLastLifeIsNoOffer(t *testing.T) {
	defer func() { DebugOfferLastLife = false }()
	for _, tc := range []struct {
		card   string
		board  []string
		life   int16
		mode   uint8
		listed bool
	}{
		{"Goblin Bushwhacker", []string{"Barbarian Ring", "Barbarian Ring"}, 2, 1, false},
		{"Goblin Bushwhacker", []string{"Barbarian Ring", "Barbarian Ring"}, 3, 1, true},
		{"Goblin Bushwhacker", []string{"Barbarian Ring", "Barbarian Ring"}, 2, 0, true},
		{"Goblin Bushwhacker", []string{"Mountain", "Barbarian Ring"}, 1, 1, false},
		{"Goblin Bushwhacker", []string{"Mountain", "Barbarian Ring"}, 2, 1, true},
		{"Goblin Bushwhacker", []string{"Mountain", "Barbarian Ring"}, 1, 0, true},
	} {
		for _, off := range []bool{false, true} {
			DebugOfferLastLife = off
			sc, id := offerScen(t, LockstepConfig(SurfaceFull), tc.board, []string{tc.card}, nil)
			s := sc.s
			s.pl[0].life = tc.life
			readySources(s)
			s.BotMenu()
			var d Decision
			s.StepInto(&d)
			i := slices.IndexFunc(d.Options[:d.N], func(a Action) bool {
				return a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id[tc.card] && a.Mode() == tc.mode
			})
			made := i >= 0 && finishPlay(s, d.Options[i])
			if DebugSolver && !tc.listed {
				if !made {
					t.Errorf("the solver's kicked %s isn't made: a Ring takes the last life when nothing is owed any more", tc.card)
				}
				continue
			}
			if (i >= 0) != (tc.listed || off) {
				t.Errorf("%s, %v at %d life, switch %v: mode %d listed %v", tc.card, tc.board, tc.life, off, tc.mode, i >= 0)
			} else if i >= 0 && made != tc.listed {
				t.Errorf("%s, %v at %d life, switch %v: mode %d is taken back %v", tc.card, tc.board, tc.life, off, tc.mode, tc.listed)
			}
		}
	}
}

// TestLastLifeKeepsMixedAnswers: Fiend Artisan's {B/G}{B/G} is paid by Swamp and Forest at 1 life, with one {B} and one {G}. The
// menu lists it, though neither all first answers nor all last ones pay.
func TestLastLifeKeepsMixedAnswers(t *testing.T) {
	sc, id := offerScen(t, LockstepConfig(SurfaceFull), []string{"Swamp", "Forest", "Barbarian Ring", "Solar Transformer"}, []string{"Fiend Artisan"}, nil)
	s := sc.s
	s.pl[0].life, s.g.energy[0] = 1, 2
	readySources(s)
	s.BotMenu()
	if _, ok := playAt(s, id["Fiend Artisan"], AkCast); !ok {
		t.Error("Fiend Artisan isn't offered")
	}
}

// TestRestrictedManaPaysReducedX: It That Heralds the End makes Kozilek's Command ({X}{C}{C}) cost {1} less from mana value 7,
// and Sage of the Unknowable's mana pays for it, so X counts both.
func TestRestrictedManaPaysReducedX(t *testing.T) {
	defer func() { DebugXReducedPlain = false }()
	const herald, sage = "It That Heralds the End", "Sage of the Unknowable"
	for _, tc := range []struct {
		board []string
		float uint8
		most  int
		plain int // with the switch
	}{
		{[]string{herald, sage, "Forest", "Arena of Glory"}, 3, 5, 4},
		{[]string{herald, sage, sage, sage, sage, sage}, 2, 6, 5},
		{[]string{herald, "Snow-Covered Wastes", "Snow-Covered Wastes", "Snow-Covered Wastes"}, 3, 5, 5},
		{[]string{herald, "Forest", "Forest", "Forest"}, 2, 3, 3},
	} {
		for _, off := range []bool{false, true} {
			DebugXReducedPlain = off
			cfg := LockstepConfig(SurfaceFull)
			cfg.NoElide = true
			sc, id := offerScen(t, cfg, tc.board, []string{"Kozilek's Command"}, nil)
			readySources(sc.s)
			sc.s.pl[0].pool[kop.C] = tc.float
			a, ok := playAt(sc.s, id["Kozilek's Command"], AkCast)
			if !ok {
				t.Fatalf("%v: not offered", tc.board)
			}
			xs, _, bad := xAnswers(sc.s, a, 1)
			want := tc.most
			if off {
				want = tc.plain
			}
			if len(xs) == 0 || slices.Max(xs) != want || bad != "" {
				t.Errorf("%v, switch %v: X %v (%s), want up to %d", tc.board, off, xs, bad, want)
			}
		}
	}
}

// TestSourcesShareEnergyOnPips: one {E} makes {B} from one of two Solar Transformers, so {1}{B}{B} beside an Island takes two
// (CR 118.3).
func TestSourcesShareEnergyOnPips(t *testing.T) {
	defer func() { DebugEnergyEachSource = false }()
	for _, tc := range []struct {
		energy, owed uint8 // owed: the {E} the cast itself still pays
		off, wants   bool
	}{{0, 0, false, false}, {1, 0, false, false}, {2, 0, false, true}, {2, 1, false, false}, {3, 1, false, true}, {1, 0, true, true}} {
		DebugEnergyEachSource = tc.off
		sc, _ := offerScen(t, PlayAllConfig(), []string{"Island", "Solar Transformer", "Solar Transformer"}, []string{"Dismember"}, nil)
		s := sc.s
		readySources(s)
		s.g.energy[0] = tc.energy
		if tc.owed > 0 {
			s.ctl, s.bld().payEnergy = ctlBuild, tc.owed
		}
		var av avail
		s.availFor(s.k(), 0, &av)
		s.widenPipCtrSecond(s.k(), 0, &av)
		var cost kop.ManaCost
		cost.Generic, cost.Pips[kop.B] = 1, 2
		if got := av.affords(&cost, pipMaskOf(&cost), 0); got != tc.wants {
			t.Errorf("energy %d, %d owed, switch %v: {1}{B}{B} affordable %v", tc.energy, tc.owed, tc.off, got)
		}
	}
}
