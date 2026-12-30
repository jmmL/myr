package dirac

import (
	"fmt"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// lowLifeCast casts card at life from board, taking the first answer to every question. offered is false where the menu (bots' when
// cfg is theirs) lacks it, and paid where the play is taken back. hurt counts the lands tapped that deal 1 damage.
func lowLifeCast(t *testing.T, cfg Config, board []string, card string, life int16, pool [6]uint8) (offered, paid bool, left, hurt int16) {
	t.Helper()
	cfg.NoElide = true
	sc, id := offerScen(t, cfg, board, []string{card}, nil)
	s := sc.s
	readySources(s)
	s.pl[0].life = life
	copy(s.pl[0].pool[:], pool[:])
	if cfg.PlanFees {
		s.BotMenu()
	}
	a, ok := playAt(s, id[card], AkCast)
	if !ok {
		return false, false, life, 0
	}
	undos := s.undos
	var d Decision
	s.Apply(a)
	for s.StepInto(&d); d.Kind != DkPriority && d.Kind != DkNone; s.StepInto(&d) {
		s.Apply(d.Options[0])
	}
	for _, land := range []string{"Barbarian Ring", "Cephalid Coliseum"} {
		c, ok := id[land]
		for m := s.ctrlM[0]; ok && m.any(); m = m.rest() {
			if pm := &s.perms[m.first()]; pm.flags&pfTapped != 0 && s.objs[pm.obj].card == c {
				hurt++
			}
		}
	}
	return true, s.undos == undos, s.pl[0].life, hurt
}

// TestLastLifeKeptByRestrictedMana: Sage of the Unknowable's {C} may only be spent on a colorless spell (CR 106.6), and it pays
// where a land that deals 1 damage would take the last life (CR 601.2g).
func TestLastLifeKeptByRestrictedMana(t *testing.T) {
	const sage = "Sage of the Unknowable"
	defer func() { DebugLastLifePlain = false }()
	for _, tc := range []struct {
		name  string
		cfg   Config
		board []string
		card  string
		life  int16
		pool  [6]uint8 // WUBRGC
	}{
		{"wild", PlayAllConfig(), []string{"Cephalid Coliseum", "Arena of Glory", sage}, "Ulalek, Fused Atrocity", 1, [6]uint8{3: 1, 5: 3}},
		{"command", LockstepConfig(SurfaceFull), []string{"Barbarian Ring", "Deserted Temple", sage}, "Kozilek's Command", 1, [6]uint8{}},
		{"two sages", LockstepConfig(SurfaceFull), []string{"Cephalid Coliseum", sage, sage}, "Kozilek's Command", 1, [6]uint8{}},
		// {X}{R}{R}: Mountain and Barbarian Ring pay it, so Cephalid Coliseum's damage is the one to avoid
		{"later land", LockstepConfig(SurfaceFull), []string{"Mountain", "Cephalid Coliseum", "Barbarian Ring", "Campus Guide"}, "Goblin Negotiation", 2, [6]uint8{}},
	} {
		for _, off := range []bool{false, true} {
			if notSolver(tc.cfg, off) {
				continue
			}
			DebugLastLifePlain = off
			offered, paid, left, _ := lowLifeCast(t, tc.cfg, tc.board, tc.card, tc.life, tc.pool)
			if good := offered && paid && left == 1; good == off {
				t.Errorf("%s, switch %v: offered %v, paid %v, %d life left", tc.name, off, offered, paid, left)
			}
		}
	}
}

// TestGrantedManaSearchTakesDamage: beside Path of Annihilation, which gives Eldrazi mana abilities, Barbarian Ring and Cephalid
// Coliseum still deal their damage (CR 605.1a). So a payment that taps one more than the life total bears is no payment.
func TestGrantedManaSearchTakesDamage(t *testing.T) {
	defer func() { DebugGrantPainFree = false }()
	for _, off := range []bool{false, true} {
		if notSolver(PlayAllConfig(), off) {
			continue
		}
		DebugGrantPainFree = off
		for _, tc := range []struct {
			board []string
			card  string
			life  int16
			free  bool // the search used to tap one without its damage
		}{
			{[]string{"Plains", "Barbarian Ring", "Arena of Glory", "Cephalid Coliseum", "Cephalid Coliseum", "Path of Annihilation", offerSpawn, offerSpawn}, "Riddle Gate Gargoyle", 1, true},
			{[]string{"Barbarian Ring", "Arena of Glory", "Arena of Glory", "Arena of Glory", "Path of Annihilation", offerSpawn, offerSpawn}, "Eladamri, Korvecdal", 20, false},
			{[]string{"Barbarian Ring", "Arena of Glory", "Path of Annihilation", offerSpawn, offerSpawn}, "Eladamri, Korvecdal", 20, false},
			{[]string{"Barbarian Ring", "Path of Annihilation", offerSpawn, offerSpawn}, "Eladamri, Korvecdal", 20, false},
			{[]string{"Barbarian Ring", "Path of Annihilation", offerSpawn, offerSpawn}, "Eladamri, Korvecdal", 1, false},
		} {
			DebugKeepNeutralFilts = tc.free && off // without Arena of Glory's exert left out (mana_filterneutral.go) the search still taps it
			offered, paid, left, hurt := lowLifeCast(t, PlayAllConfig(), tc.board, tc.card, tc.life, [6]uint8{})
			DebugKeepNeutralFilts = false
			if good := offered && paid && left == tc.life-hurt; good == (off && tc.free) {
				t.Errorf("switch %v, %v %d life: offered %v, paid %v, %d left hurt %d", off, tc.board, tc.life, offered, paid, left, hurt)
			}
		}
	}
}

// TestTowerPaysPhyrexianPipsBesidePainfulLand: at low life Phyrexian Tower's {B}{B} is made before Dismember or K'rrik, Son of
// Yawgmoth is cast, also when other lands make as much mana of the wrong colours (CR 601.2g). The play used to be taken back.
func TestTowerPaysPhyrexianPipsBesidePainfulLand(t *testing.T) {
	const tower, coliseum, guide = "Phyrexian Tower", "Cephalid Coliseum", "Campus Guide"
	defer func() { DebugPhyAmountAlone = false }()
	for _, tc := range []struct {
		card  string
		board []string
		life  int16
	}{
		{"Dismember", []string{"Mountain", tower, guide, guide, coliseum}, 1},
		{"K'rrik, Son of Yawgmoth", []string{"Forest", "Swamp", "Mountain", "Mountain", tower, "Llanowar Elves", guide, coliseum}, 3},
	} {
		for _, off := range []bool{false, true} {
			DebugPhyAmountAlone = off
			offered, paid, left, _ := lowLifeCast(t, LockstepConfig(SurfaceFull), tc.board, tc.card, tc.life, [6]uint8{})
			if good := offered && paid && left > 0; good == off {
				t.Errorf("%s at %d life, switch %v: offered %v, paid %v, %d life left", tc.card, tc.life, off, offered, paid, left)
			}
		}
	}
}

// TestPlanDamageLeavesLessForPips: the damage of the lands that pay the rest of a cost is gone before its Phyrexian pips are paid,
// so at 6 life beside two of Cephalid Coliseum K'rrik, Son of Yawgmoth's three don't all take life, and Phyrexian Tower's {B}{B} is
// there when the player is asked (CR 119.4, 601.2g).
func TestPlanDamageLeavesLessForPips(t *testing.T) {
	defer func() { DebugPhyHalfFree = false }()
	for _, off := range []bool{false, true} {
		DebugPhyHalfFree = off
		cfg := LockstepConfig(SurfaceFull)
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, []string{"Cephalid Coliseum", "Plains", "Mountain", "Phyrexian Tower", "Cephalid Coliseum", "Campus Guide"},
			[]string{"K'rrik, Son of Yawgmoth"}, nil)
		s := sc.s
		readySources(s)
		s.pl[0].life = 6
		a, ok := playAt(s, id["K'rrik, Son of Yawgmoth"], AkCast)
		if !ok {
			t.Fatal("K'rrik, Son of Yawgmoth isn't offered")
		}
		s.Apply(a)
		var d Decision
		s.StepInto(&d)
		if made := s.pl[0].pool[kop.B] == 2; made == off {
			t.Errorf("switch %v: %d options, pool %v", off, d.N, s.pl[0].pool)
		}
	}
}

// TestPlanDamageBesideAnUnpricedSource: Bloom Tender may make the pip that City of Brass's damage leaves no life for, so K'rrik,
// Son of Yawgmoth is offered at 6 life as at 7.
func TestPlanDamageBesideAnUnpricedSource(t *testing.T) {
	for _, life := range []int16{6, 7} {
		board := []string{"Phyrexian Tower", "Bloom Tender", "Forest", "Llanowar Elves", "Cephalid Coliseum"}
		sc, id := offerScen(t, LockstepConfig(SurfaceAutopay), board, []string{"K'rrik, Son of Yawgmoth"}, nil)
		s := sc.s
		readySources(s)
		s.pl[0].life = life
		if _, ok := playAt(s, id["K'rrik, Son of Yawgmoth"], AkCast); !ok {
			t.Errorf("not offered at %d life", life)
		}
	}
}

// TestKickedCastTapsWithTheSacrificeLast: at 3 life Phyrexian Tower, three of Barbarian Ring and Sage of the Unknowable pay for a
// kicked Voidpouncer when Sage of the Unknowable taps for {C}, two of the Rings make {R}{R} and the Tower then takes the Sage (CR
// 601.2g, 605.3a). The cast tapped all three Rings as it began, so it killed the player and wasn't on the menu.
func TestKickedCastTapsWithTheSacrificeLast(t *testing.T) {
	defer func() { DebugKickedTapsBeforeSac = false }()
	for _, off := range []bool{false, true} {
		if notSolver(PlayAllConfig(), off) {
			continue
		}
		DebugKickedTapsBeforeSac = off
		sc, id := offerScen(t, PlayAllConfig(), []string{"Phyrexian Tower", "Barbarian Ring", "Barbarian Ring", "Barbarian Ring", "Sage of the Unknowable"},
			[]string{"Voidpouncer"}, nil)
		s := sc.s
		readySources(s)
		s.pl[0].life = 3
		s.BotMenu()
		var d Decision
		s.StepInto(&d)
		i := slices.IndexFunc(d.Options[:d.N], func(a Action) bool {
			return a.Kind() == AkCast && a.Mode() == 1 && s.objs[Obj(a.Source())].card == id["Voidpouncer"]
		})
		if (i < 0) != off {
			t.Fatalf("switch %v: option %d of %v", off, i, d.Options[:d.N])
		}
		if off {
			continue
		}
		undos := s.undos
		s.Apply(d.Options[i])
		for s.StepInto(&d); d.Kind != DkPriority && d.Kind != DkNone; s.StepInto(&d) {
			s.Apply(d.Options[0])
		}
		if s.undos != undos || s.pl[0].life != 1 || s.sp != 1 {
			t.Errorf("taken back %v, life %d, %d on the stack", s.undos != undos, s.pl[0].life, s.sp)
		}
	}
}

// pipFaces casts card from board and returns the final life and energy of every way to answer its pips, by the faces (B or L), as c1's
// menu poses them; "undone" where the cast is taken back.
func pipFaces(t *testing.T, board []string, card string, life int16, energy uint8, pool [6]uint8) map[string]string {
	t.Helper()
	cfg := PlayAllConfig()
	cfg.NoElide = true
	sc, id := offerScen(t, cfg, board, []string{card}, nil)
	s := sc.s
	readySources(s)
	s.pl[0].life, s.g.energy[0], s.pl[0].pool = life, energy, pool
	s.BotMenu()
	got := map[string]string{}
	a, ok := playAt(s, id[card], AkCast)
	if !ok {
		return got
	}
	var walk func(s *State, a Action, path string)
	walk = func(s *State, a Action, path string) {
		w := new(State)
		w.CopyFrom(s)
		w.Apply(a)
		var d Decision
		switch w.StepInto(&d); {
		case w.undos != s.undos:
			got[path] = "undone"
		case d.Kind == DkNone || d.Kind == DkPriority || d.Player != 0:
			got[path] = fmt.Sprintf("%d life %d energy", w.pl[0].life, w.g.energy[0])
		default:
			for _, b := range d.Options[:d.N] {
				face := ""
				if d.Kind == DkChoose && d.Sub == ChGenPip {
					if face = "B"; b.Mode() == phyrexianLife {
						face = "L"
					}
				}
				walk(w, b, path+face)
			}
		}
	}
	walk(s, a, "")
	return got
}

// TestEnergyPaysPhyrexianPips: Solar Transformer makes the second {B} of Dismember or K'rrik, Son of Yawgmoth for an energy (CR
// 107.4f, 601.2g), and Accursed Marauder's {B} beside K'rrik. The window took its {C}, so that way to pay wasn't offered.
func TestEnergyPaysPhyrexianPips(t *testing.T) {
	defer func() { DebugPhyNoEnergy = false }()
	for _, tc := range []struct {
		card   string
		board  []string
		life   int16
		energy uint8
		pool   [6]uint8
		way    string
		want   string // "" where the way isn't there
		was    string // without the fix
	}{
		{"Dismember", []string{"Swamp", "Llanowar Elves", "Solar Transformer"}, 6, 2, [6]uint8{}, "BB", "6 life 1 energy", ""},
		{"Dismember", []string{"Swamp", "Llanowar Elves", "Solar Transformer"}, 2, 2, [6]uint8{}, "BB", "2 life 1 energy", ""},
		{"Dismember", []string{"Swamp", "Llanowar Elves", "Solar Transformer"}, 2, 2, [6]uint8{kop.C: 2}, "BB", "2 life 1 energy", ""},
		{"Dismember", []string{"Swamp", "Llanowar Elves", "Solar Transformer"}, 6, 0, [6]uint8{}, "BB", "", ""},
		{"Dismember", []string{"Solar Transformer", "Solar Transformer", "Mountain", "Voidpouncer"}, 3, 1, [6]uint8{}, "BL", "1 life 0 energy", "1 life 0 energy"},
		{"Dismember", []string{"Solar Transformer", "Solar Transformer", "Mountain", "Voidpouncer"}, 3, 1, [6]uint8{}, "BB", "", ""},
		{"Accursed Marauder", []string{"K'rrik, Son of Yawgmoth", "Solar Transformer", "Snow-Covered Wastes"}, 6, 2, [6]uint8{}, "B", "6 life 1 energy", ""},
	} {
		for _, off := range []bool{false, true} {
			if notSolver(PlayAllConfig(), off) {
				continue
			}
			DebugPhyNoEnergy = off
			want := tc.want
			if off {
				want = tc.was
			}
			if got := pipFaces(t, tc.board, tc.card, tc.life, tc.energy, tc.pool); got[tc.way] != want {
				t.Errorf("switch %v: %s, %v at %d life: %s gives %q, want %q (all: %v)", off, tc.card, tc.board, tc.life, tc.way, got[tc.way], want, got)
			}
		}
	}
}

// TestPipLifeIsPaidAtTheEnd: at 2 life with {C}{C}{C}{C}{C}{G}{G} floating, Phyrexian Tower's {B}{B} pays two of K'rrik, Son of
// Yawgmoth's three pips and the last 2 life the third. That ends the game with the cast paid for; the menu took it for one that
// wasn't, and kept the third {B} that nothing makes.
func TestPipLifeIsPaidAtTheEnd(t *testing.T) {
	defer func() { DebugPipLifeUnpaid = false }()
	for _, off := range []bool{false, true} {
		if notSolver(PlayAllConfig(), off) {
			continue
		}
		DebugPipLifeUnpaid = off
		got := pipFaces(t, []string{"Phyrexian Tower", "It That Heralds the End"}, "K'rrik, Son of Yawgmoth", 2, 0, [6]uint8{kop.G: 2, kop.C: 5})
		if _, dead := got["BBB"]; dead != off || got["BBL"] != "0 life 0 energy" {
			t.Errorf("switch %v: %v", off, got)
		}
	}
}

// TestPipLifeBesideKrrik: K'rrik, Son of Yawgmoth in play lets 2 life pay Starscape Cleric's {B}, the last 2 with mana left over too.
// (DebugPipLifeUnpaid no longer hides it: the cost kept from before the game ended has the {B} as K'rrik writes it.)
func TestPipLifeBesideKrrik(t *testing.T) {
	got := pipFaces(t, []string{"Swamp", "K'rrik, Son of Yawgmoth"}, "Accursed Marauder", 2, 0, [6]uint8{kop.C: 2})
	if got["L"] != "0 life 0 energy" || got["B"] != "2 life 0 energy" {
		t.Error(got)
	}
}

// TestXCastWithTapsAndEnergy: once Archway of Innovation has given it improvise, Decree of Justice at X = 0 is paid by Plains, Solar
// Transformer's {W} for an energy, a Swamp and Fishing Pole's tap (CR 601.2b, 702.126a).
func TestXCastWithTapsAndEnergy(t *testing.T) {
	defer func() { DebugTapFitNoX = false }()
	const archway, decree = "Archway of Innovation", "Decree of Justice"
	for _, tc := range []struct {
		energy    uint8
		off, want bool
	}{{1, false, true}, {0, false, false}, {1, true, false}} {
		if notSolver(PlayAllConfig(), tc.off) {
			continue
		}
		DebugTapFitNoX = tc.off
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, []string{archway, "Island", "Swamp", "Plains", "Solar Transformer", "Fishing Pole"}, []string{decree}, nil)
		s := sc.s
		readySources(s)
		s.g.energy[0] = tc.energy
		s.BotMenu()
		a, ok := playAt(s, id[archway], AkActivate)
		if !ok {
			t.Fatal("Archway of Innovation's ability isn't offered")
		}
		s.Apply(a)
		var d Decision
		for s.StepInto(&d); s.sp != 0; s.StepInto(&d) {
			s.Apply(d.Options[0])
		}
		if a, ok = playAt(s, id[decree], AkCast); ok != tc.want {
			t.Errorf("%+v: offered %v", tc, ok)
		} else if ok && !finishPlay(s, a) {
			t.Errorf("%+v: taken back", tc)
		}
	}
}
