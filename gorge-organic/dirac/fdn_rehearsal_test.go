package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestMayFlashFromSources: Harbinger of the Tides may be cast as though it had
// flash for {2} more, from untapped lands on both menus (CR 601.3b, 601.2g).
func TestMayFlashFromSources(t *testing.T) {
	for lands, want := range map[int]bool{4: true, 3: false} {
		for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
			var board []string
			for range lands {
				board = append(board, "Island")
			}
			sc, id := offerScenIn(t, cardsettest.Synth(t, "std-fdn"), cfg, board, []string{"Harbinger of the Tides"}, nil)
			s := sc.s
			s.active = 1 // the opponent's turn
			a, got := playAt(s, id["Harbinger of the Tides"], AkMayFlash)
			if got != want {
				t.Errorf("%d Islands (offerAll %d): offered %v, want %v", lands, cfg.OfferAll, got, want)
			}
			if got && !finishPlay(s, a) {
				t.Errorf("%d Islands (offerAll %d): the play was taken back", lands, cfg.OfferAll)
			}
		}
	}
}

// TestMayFlashFromNewHorizons: the two mana of an Island under New Horizons pay for Harbinger of the Tides' flash too (CR 601.2g).
func TestMayFlashFromNewHorizons(t *testing.T) {
	for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
		for board, want := range map[[3]string]bool{{"Island", "Forest", "Island"}: true, {"Forest", "Forest", "Island"}: true, {"Forest", "Island"}: false} {
			b := []string{"New Horizons"}
			for _, n := range board {
				if n != "" {
					b = append(b, n)
				}
			}
			sc, id := offerScenIn(t, cardsettest.Synth(t, "std-fdn"), cfg, b, []string{"Harbinger of the Tides"}, nil)
			s := sc.s
			enchantALand(s, id["New Horizons"])
			s.active = 1 // the opponent's turn
			a, got := playAt(s, id["Harbinger of the Tides"], AkMayFlash)
			if got != want {
				t.Errorf("%v (offerAll %d): offered %v, want %v", board, cfg.OfferAll, got, want)
			}
			if got && !finishPlay(s, a) {
				t.Errorf("%v (offerAll %d): the play was taken back", board, cfg.OfferAll)
			}
		}
	}
}

// TestOrbBesideGoggles: one payment spends the mana of Carnelian Orb of Dragonkind
// and of Pyromancer's Goggles, and each rider reads its own (CR 106.6): the Dragon
// gains haste, the red instant is copied.
func TestOrbBesideGoggles(t *testing.T) {
	set := cardsettest.Synth(t, "std-fdn")
	both := []string{"Carnelian Orb of Dragonkind", "Pyromancer's Goggles"}
	cfg := PlayAllConfig()
	cfg.NoElide = true // stop in the turn of the cast
	cast := func(card string, board ...string) (*State, map[string]CardID) {
		sc, id := offerScenIn(t, set, cfg, append(board, both...), []string{card}, nil)
		a, ok := playAt(sc.s, id[card], AkCast)
		if !ok || !finishPlay(sc.s, a) || sc.s.Stalled() {
			t.Fatalf("%s: offered %v, stall %q", card, ok, StallName(sc.s.StallReason()))
		}
		return sc.s, id
	}
	s, id := cast("Shivan Dragon", "Mountain", "Mountain", "Mountain", "Mountain")
	at := func(s *State, c CardID) Slot {
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			if s.cardAt(m.first()) == c {
				return m.first()
			}
		}
		t.Fatal("not on the battlefield")
		return NoSlot
	}
	if s.kw(s.k(), at(s, id["Shivan Dragon"]))&kop.KwHaste == 0 {
		t.Error("Shivan Dragon has no haste")
	}
	s, id = cast("Sure Strike", "Savannah Lions")
	if pw := s.power(s.k(), at(s, id["Savannah Lions"])); pw != 8 {
		t.Errorf("Savannah Lions has power %d, want 8: Sure Strike and its copy", pw)
	}
}

// TestKickedNoTargetFromGrantedMana: a kicked Divine Resilience takes any number
// of targets, so it is offered without a creature, and the {C} of a land under
// Imprisoned in the Moon helps to pay it, in the comparison with gorge too
// (CR 601.2b, 601.2c, 605.1a). Unkicked it needs its target.
func TestKickedNoTargetFromGrantedMana(t *testing.T) {
	gorge := PlayConfig()
	gorge.PlanFees = false
	for _, cfg := range []Config{gorge, PlayConfig(), PlayAllConfig()} {
		for plains, want := range map[int]bool{3: true, 2: false} {
			board := []string{"Island", "Imprisoned in the Moon"}
			for range plains {
				board = append(board, "Plains")
			}
			sc, id := offerScenIn(t, cardsettest.Synth(t, "std-fdn"), cfg, board, []string{"Divine Resilience"}, nil)
			s := sc.s
			var moon, land Slot
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				switch s.cardAt(m.first()) {
				case id["Imprisoned in the Moon"]:
					moon = m.first()
				case id["Island"]:
					land = m.first()
				}
			}
			s.perms[moon].attached = land
			s.loseAllOnset(sc.k, moon, land)
			var d Decision
			s.StepInto(&d)
			var kicked, plain bool
			for _, a := range d.Options[:d.N] {
				if a.Kind() == AkCast {
					kicked = kicked || a.Mode() == 1
					plain = plain || a.Mode() == 0
				}
			}
			if kicked != want || plain {
				t.Errorf("%d Plains (planFees %v, offerAll %d): kicked %v, plain %v, want %v, false", plains, cfg.PlanFees, cfg.OfferAll, kicked, plain, want)
			}
		}
	}
}

// TestTenderPaysTargetPricedCast: Luminous Rebuke costs {4}{W} at an untapped creature. Four lands and the {G} of Bloom Tender pay it
// (CR 601.2g); three lands and the Tender don't, unless the target is tapped ({3} less).
func TestTenderPaysTargetPricedCast(t *testing.T) {
	for _, tc := range []struct {
		lands  []string
		tapped bool
		want   bool
	}{
		{[]string{"Forest", "Mountain", "Plains", "Mountain"}, false, true},
		{[]string{"Mountain", "Plains", "Mountain"}, false, false},
		{[]string{"Plains"}, true, true},
	} {
		for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
			sc, id := offerScenIn(t, cardsettest.Set(t, "fdnblbmh3"), cfg, append([]string{"Bloom Tender"}, tc.lands...), []string{"Luminous Rebuke", "Dazzling Angel"}, nil)
			o := sc.perm(id["Dazzling Angel"], 1)
			if tc.tapped {
				sc.s.perms[sc.slot(o)].flags |= pfTapped
			}
			a, got := playAt(sc.s, id["Luminous Rebuke"], AkCast)
			if got != tc.want {
				t.Errorf("%v, tapped %v (offerAll %d): offered %v, want %v", tc.lands, tc.tapped, cfg.OfferAll, got, tc.want)
			}
			if got && !finishPlay(sc.s, a) {
				t.Errorf("%v, tapped %v (offerAll %d): taken back", tc.lands, tc.tapped, cfg.OfferAll)
			}
		}
	}
}

// TestFreeCastPaysItsEitherOrPart: Eaten Alive ({B}, "sacrifice a creature or pay {3}{B}") cast for nothing under Omniscience still owes
// one of the two (CR 118.9d). With no creature, four untapped lands with a Swamp pay {3}{B}; three lands don't.
func TestFreeCastPaysItsEitherOrPart(t *testing.T) {
	for _, tc := range []struct {
		board []string
		want  bool
	}{
		{[]string{"Mountain", "Island", "Swamp", "Mountain"}, true},
		{[]string{"Mountain", "Island", "Swamp"}, false},
		{[]string{"Mountain", "Island", "Mountain", "Mountain"}, false},
		{[]string{"Llanowar Elves"}, true},
	} {
		for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
			sc, id := offerScenIn(t, cardsettest.Synth(t, "std-fdn"), cfg, append([]string{"Omniscience"}, tc.board...), []string{"Eaten Alive", "Dazzling Angel"}, nil)
			angel := sc.perm(id["Dazzling Angel"], 1)
			a, got := playAt(sc.s, id["Eaten Alive"], AkCast)
			if got != tc.want {
				t.Errorf("%v (offerAll %d): offered %v, want %v", tc.board, cfg.OfferAll, got, tc.want)
				continue
			}
			// (with the Elves the first target is the creature that is then sacrificed)
			if got && (!finishPlay(sc.s, a) || len(tc.board) > 1 && sc.s.objs[angel].zone != kop.ZoneExile) {
				t.Errorf("%v (offerAll %d): taken back, or the Angel isn't exiled", tc.board, cfg.OfferAll)
			}
		}
	}
}

// TestManyCastsBesideTender: a hand of more casts than gorge searches mana for (potentialScriptPlays), each paid only with the {G} of
// Bloom Tender, is offered whole where bots and people play (CR 601.2g, 402.2: a hand can hold any number of cards).
func TestManyCastsBesideTender(t *testing.T) {
	for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
		sc, id := offerScenIn(t, cardsettest.Set(t, "fdnblbmh3"), cfg, []string{"Bloom Tender"}, []string{"Llanowar Elves"}, nil)
		for range potentialScriptPlays + 1 {
			sc.hand(id["Llanowar Elves"], 0)
		}
		var d Decision
		sc.s.StepInto(&d)
		n := 0
		for _, a := range d.Options[:d.N] {
			if a.Kind() == AkCast {
				n++
			}
		}
		if want := potentialScriptPlays + 2; n != want {
			t.Errorf("offerAll %d: %d casts offered, want %d", cfg.OfferAll, n, want)
		}
	}
}
