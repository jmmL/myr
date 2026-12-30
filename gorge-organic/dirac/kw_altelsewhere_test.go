package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

const (
	aeKeeper    = "Twisted Riddlekeeper" // {8}, Emerge {5}{C}{U}
	aeDrifter   = "Nulldrifter"          // {7}, Evoke {2}{U}
	aeHerigast  = "Herigast, Erupting Nullkite"
	aeEladamri  = "Eladamri, Korvecdal" // cast creature spells from the top of your library
	aeMuldrotha = "Muldrotha, the Gravetide"
	aeSix       = "Six" // nonland permanent cards in your graveyard have retrace
)

// aeScen puts card from zone lib, grave, exile or hand beside board; every permanent
// can tap.
func aeScen(t *testing.T, cfg Config, board []string, zone, card string, hand ...string) (*scen, map[string]CardID, Obj) {
	t.Helper()
	cfg.NoElide = true
	sc, id := offerScen(t, cfg, board, hand, []string{card}) // (the graveyard copy brings the card into the table)
	s := sc.s
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		s.perms[m.first()].flags &^= pfTapped | pfSick
	}
	var o Obj
	switch zone {
	case "grave":
		o = s.pl[0].grave[0]
	case "hand":
		o = sc.hand(id[card], 0)
	case "lib":
		o = sc.obj(id[card], 0)
		s.pl[0].libTop(o)
		s.objs[o].zone = kop.ZoneLibrary
	case "exile":
		o = sc.obj(id[card], 0)
		s.place(o, kop.ZoneExile, false)
	}
	return sc, id, o
}

// aeCasts is o's offered casts for an evoke or emerge cost.
func aeCasts(sc *scen, o Obj) (evoke, emerge []Action) {
	var d Decision
	sc.s.StepInto(&d)
	for _, a := range d.Options[:d.N] {
		switch {
		case a.Source() != TCode(o):
		case a.Kind() == AkCast && a.Target() == castEvokeTgt:
			evoke = append(evoke, a)
		case a.Kind() == AkMayFlash:
			emerge = append(emerge, a)
		}
	}
	return
}

// aePlay applies a and answers its questions with the first option until
// priority with an empty stack.
func aePlay(t *testing.T, name string, sc *scen, a Action) {
	t.Helper()
	s := sc.s
	undos := s.undos
	s.Apply(a)
	sc.resolveAll(t)
	if s.undos != undos {
		t.Errorf("%s: the cast was taken back", name)
	}
}

func aeNames(sc *scen, o Obj) string { return sc.k.t.Cards[sc.s.objs[o].card].Name }

func aeCount(sc *scen, list []Obj, name string) (n int) {
	for _, o := range list {
		if aeNames(sc, o) == name {
			n++
		}
	}
	return
}

var aeBlue = []string{"Island", "Island", "Island"}

func TestEvokeElsewhere(t *testing.T) {
	for _, tc := range []struct {
		name  string
		board []string
		zone  string
		want  int
	}{
		{"from the hand", aeBlue, "hand", 1},
		{"from the library's top, Eladamri", append([]string{aeEladamri}, aeBlue...), "lib", 1},
		{"from the graveyard, Muldrotha", append([]string{aeMuldrotha}, aeBlue...), "grave", 1},
		{"unpayable", []string{aeEladamri, "Island", "Island"}, "lib", 0},
		{"no permission", aeBlue, "lib", 0},
		{"graveyard without permission", aeBlue, "grave", 0},
	} {
		for _, cfg := range []Config{PlayAllConfig(), PlayConfig()} {
			sc, _, o := aeScen(t, cfg, tc.board, tc.zone, aeDrifter)
			evoke, _ := aeCasts(sc, o)
			if len(evoke) != tc.want {
				t.Errorf("%s: evoke offered %d times, want %d", tc.name, len(evoke), tc.want)
				continue
			}
			if tc.want == 0 {
				continue
			}
			aePlay(t, tc.name, sc, evoke[0])
			if ob := &sc.s.objs[o]; ob.zone != kop.ZoneGraveyard {
				t.Errorf("%s: the evoked Nulldrifter is in zone %d, want the graveyard", tc.name, ob.zone)
			}
		}
	}
}

func TestEmergeElsewhere(t *testing.T) {
	board := func(extra ...string) []string {
		return append(append([]string{"Serra Angel"}, extra...), "Island") // MV 5: {C}{U} is left
	}
	for _, tc := range []struct {
		name  string
		board []string
		zone  string
		want  int
	}{
		{"from the hand", board("Three Tree Mascot"), "hand", 1},
		{"from the library's top", board(aeEladamri, "Island"), "lib", 1},
		{"from the graveyard", board(aeMuldrotha, "Three Tree Mascot"), "grave", 1},
		{"unpayable", []string{aeEladamri, "Island"}, "lib", 0},
		{"no permission", board("Island"), "lib", 0},
	} {
		for _, cfg := range []Config{PlayAllConfig(), PlayConfig()} {
			sc, _, o := aeScen(t, cfg, tc.board, tc.zone, aeKeeper)
			// {C} needs a colourless source
			sc.s.pl[0].pool[kop.C] = 1
			_, emerge := aeCasts(sc, o)
			if len(emerge) != tc.want {
				t.Errorf("%s: emerge offered %d times, want %d", tc.name, len(emerge), tc.want)
				continue
			}
			if tc.want == 0 {
				continue
			}
			s := sc.s
			undos := s.undos
			s.Apply(emerge[0])
			var d Decision
			s.StepInto(&d)
			if d.Kind == DkChoose && d.Sub == ChCostSacrifice {
				pickNamed(t, sc, &d, "Serra Angel")
			} else {
				t.Fatalf("%s: no sacrifice asked (kind %d sub %d)", tc.name, d.Kind, d.Sub)
			}
			sc.resolveAll(t)
			if s.undos != undos || !sc.onBF(o) {
				t.Errorf("%s: the emerge cast did not resolve: undone %v, zone %d, mode %d, cfg %v", tc.name, s.undos != undos, s.objs[o].zone, emerge[0].Mode(), s.cfg)
			}
			if n := aeCount(sc, s.pl[0].grave[:s.pl[0].graveN], "Serra Angel"); n != 1 {
				t.Errorf("%s: Serra Angel was not sacrificed", tc.name)
			}
		}
	}
}

// aeExiled puts card in exile with a may-play record of kind over it.
func aeExiled(t *testing.T, cfg Config, board []string, card string, kind uint8) (*scen, Obj) {
	t.Helper()
	sc, id, _ := aeScen(t, cfg, board, "grave", card)
	s := sc.s
	o := sc.obj(id[card], 0)
	s.place(o, kop.ZoneExile, false)
	*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: s.objs[o].ver, ctrl: 0, kind: kind, until: uint8(kop.DurEOT), turn: mayWord(s.turn)}
	s.g.nmay++
	sc.k.gen.anyMayKind = true // (no card of the table makes such a record)
	return sc, o
}

// A permission that waives the mana cost offers no other alternative cost (CR
// 118.9a); a paying one does, and its mana riders cover that cost (CR 609.4b).
func TestAltElsewhereRecords(t *testing.T) {
	forests := []string{"Forest", "Forest", "Forest"}
	for _, tc := range []struct {
		name, card string
		board      []string
		kind       uint8
		want       int
	}{
		{"evoke, free", aeDrifter, aeBlue, kop.MayPlayFree, 0},
		{"evoke, paying", aeDrifter, aeBlue, 0, 1},
		{"evoke, wrong colour", aeDrifter, forests, 0, 0},
		{"evoke, any type", aeDrifter, forests, kop.MayPlayAnyType, 1},
		{"evoke, any colour", aeDrifter, forests, kop.MayPlayIgnoreColor, 1},
		{"emerge, free", aeKeeper, []string{"Serra Angel", "Island", "Island"}, kop.MayPlayFree, 0},
		{"emerge, any type", aeKeeper, []string{"Serra Angel", "Forest", "Forest"}, kop.MayPlayAnyType, 1},
		{"emerge, any colour keeps {C}", aeKeeper, []string{"Serra Angel", "Forest", "Forest"}, kop.MayPlayIgnoreColor, 0},
		{"emerge, wrong colour", aeKeeper, []string{"Serra Angel", "Forest", "Forest"}, 0, 0},
	} {
		for _, cfg := range []Config{PlayAllConfig(), PlayConfig()} {
			sc, o := aeExiled(t, cfg, tc.board, tc.card, tc.kind)
			evoke, emerge := aeCasts(sc, o)
			got := append(evoke, emerge...)
			if len(got) != tc.want {
				t.Errorf("%s (cfg %d): offered %d times, want %d", tc.name, sc.s.cfg, len(got), tc.want)
				continue
			}
			if tc.want == 0 {
				continue
			}
			aePlay(t, tc.name, sc, got[0])
			if tc.card == aeDrifter && !sc.inGrave(o) || tc.card == aeKeeper && !sc.onBF(o) {
				t.Errorf("%s (cfg %d): the cast ended in zone %d", tc.name, sc.s.cfg, sc.s.objs[o].zone)
			}
		}
	}
}

// Herigast's "Each creature spell you cast has emerge" isn't limited to the
// hand, and a printed emerge stays a choice of its own beside it.
func TestEmergeGrantedElsewhere(t *testing.T) {
	board := []string{aeHerigast, aeEladamri, "Serra Angel", "Island", "Island"}
	for _, tc := range []struct {
		card string
		want int
	}{{aeDrifter, 1}, {aeKeeper, 2}} { // (kicked too: kicker-elsewhere-voidpouncer.json)
		for _, cfg := range []Config{PlayAllConfig(), PlayConfig()} {
			sc, _, o := aeScen(t, cfg, board, "lib", tc.card)
			sc.s.pl[0].pool[kop.C] = 1
			if _, emerge := aeCasts(sc, o); len(emerge) != tc.want {
				t.Errorf("%s: emerge offered %d times, want %d", tc.card, len(emerge), tc.want)
			}
		}
	}
}

// Coram lets a card that went from the library to the graveyard this turn be
// cast: for its evoke or emerge cost too.
func TestEmergeUnderCoram(t *testing.T) {
	board := []string{"Coram, the Undertaker", aeHerigast, "Serra Angel", "Island", "Island", "Island"}
	for _, tc := range []struct {
		card          string
		milled        bool
		evoke, emerge int
	}{{aeDrifter, true, 1, 1}, {aeKeeper, true, 0, 2}, {"Wildwood Scourge", true, 0, 1}, {aeKeeper, false, 0, 0}} {
		for _, cfg := range []Config{PlayAllConfig(), PlayConfig()} {
			zone := "grave"
			if tc.milled {
				zone = "lib"
			}
			sc, _, o := aeScen(t, cfg, board, zone, tc.card)
			s := sc.s
			if tc.milled {
				s.millTop(0, 1, 0)
			}
			s.pl[0].pool[kop.C], s.pl[0].pool[kop.G] = 1, 1
			evoke, emerge := aeCasts(sc, o)
			if len(evoke) != tc.evoke || len(emerge) != tc.emerge {
				t.Errorf("%s, milled %v (offerAll %v): evoke offered %d times, want %d; emerge %d, want %d", tc.card, tc.milled, cfg.OfferAll, len(evoke), tc.evoke, len(emerge), tc.emerge)
			}
			for _, a := range append(evoke, emerge...) {
				w := *sc
				w.s = new(State)
				w.s.CopyFrom(s)
				aePlay(t, tc.card, &w, a)
			}
		}
	}
}

// A card as the evoke cost (Endurance).
func TestEvokeExileCardElsewhere(t *testing.T) {
	for _, hand := range [][]string{nil, {"Llanowar Elves"}} {
		for _, cfg := range []Config{PlayAllConfig(), PlayConfig()} {
			sc, _, o := aeScen(t, cfg, []string{aeEladamri}, "lib", "Endurance", hand...)
			evoke, _ := aeCasts(sc, o)
			if len(evoke) != len(hand) {
				t.Errorf("hand %v: evoke offered %d times", hand, len(evoke))
				continue
			}
			if len(hand) != 0 {
				aePlay(t, "Endurance", sc, evoke[0])
				if sc.onBF(o) || sc.s.pl[0].handN != 0 { // (its own trigger may bottom it from the graveyard)
					t.Errorf("Endurance was not evoked with the card exiled: zone %d, hand %d", sc.s.objs[o].zone, sc.s.pl[0].handN)
				}
			}
		}
	}
}

// Abstruse Appropriation: the exiled card may be cast, "and you may spend
// colorless mana as though it were mana of any color to cast that spell".
func TestEvokeAbstruseColorless(t *testing.T) {
	for _, cfg := range []Config{PlayAllConfig(), PlayConfig()} {
		sc, id, ab := aeScen(t, cfg, []string{aeDrifter}, "hand", "Abstruse Appropriation")
		s := sc.s
		drifter := NoObj
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			if s.cardAt(m.first()) == id[aeDrifter] {
				drifter = s.perms[m.first()].obj
			}
		}
		s.pl[0].pool[kop.W], s.pl[0].pool[kop.B], s.pl[0].pool[kop.C] = 1, 1, 2
		a, ok := playAt(s, id["Abstruse Appropriation"], AkCast)
		if !ok {
			t.Fatalf("Abstruse Appropriation isn't offered (card %v)", ab)
		}
		aePlay(t, "Abstruse", sc, a)
		s.pl[0].pool = [6]uint8{kop.C: 3}
		evoke, _ := aeCasts(sc, drifter)
		if len(evoke) != 1 {
			t.Errorf("cfg %d: evoke with {C}{C}{C} offered %d times, want 1", s.cfg, len(evoke))
			continue
		}
		aePlay(t, "evoke the exiled card", sc, evoke[0])
		if !sc.inGrave(drifter) {
			t.Errorf("cfg %d: zone %d, want the graveyard", s.cfg, s.objs[drifter].zone)
		}
	}
}

// Retrace's discard is owed beside an evoke cost that is itself a card.
func TestEvokeRetraceExileCost(t *testing.T) {
	board := []string{aeSix, "Island", "Island", "Island"}
	for _, tc := range []struct {
		hand []string
		want int
	}{{[]string{"Forest"}, 0}, {[]string{"Llanowar Elves"}, 0}, {[]string{"Forest", "Llanowar Elves"}, 1}} {
		for _, cfg := range []Config{PlayAllConfig(), PlayConfig()} {
			sc, _, o := aeScen(t, cfg, board, "grave", "Endurance", tc.hand...)
			evoke, _ := aeCasts(sc, o)
			if len(evoke) != tc.want {
				t.Errorf("hand %v: evoke offered %d times, want %d", tc.hand, len(evoke), tc.want)
				continue
			}
			if tc.want != 0 {
				aePlay(t, "Endurance", sc, evoke[0])
				if sc.s.pl[0].handN != 0 || sc.onBF(o) {
					t.Errorf("Endurance wasn't evoked for both costs: hand %d, zone %d", sc.s.pl[0].handN, sc.s.objs[o].zone)
				}
			}
		}
	}
}

// An emerge cast with retrace owes the sacrifice and the discard.
func TestEmergeRetrace(t *testing.T) {
	for _, cfg := range []Config{PlayAllConfig(), PlayConfig()} {
		sc, _, o := aeScen(t, cfg, []string{aeSix, "Serra Angel", "Island", "Island", "Island", "Island", "Island", "Island"}, "grave", aeKeeper, "Forest")
		sc.s.pl[0].pool[kop.C] = 1
		if cfg.OfferAll == 0 {
			sc.s.pl[0].pool[kop.U] = 1
		}
		_, emerge := aeCasts(sc, o)
		if len(emerge) != 1 {
			t.Errorf("cfg %d: emerge offered %d times, want 1", sc.s.cfg, len(emerge))
			continue
		}
		aePlay(t, "emerge with retrace", sc, emerge[0])
		if sc.s.pl[0].handN != 0 || !sc.onBF(o) {
			t.Errorf("hand %d, zone %d: the discard or the cast is missing", sc.s.pl[0].handN, sc.s.objs[o].zone)
		}
	}
}

// Retrace adds its discard to the evoke cost; beside a permission that needs no
// discard the cast is listed once.
func TestEvokeRetrace(t *testing.T) {
	for _, tc := range []struct {
		name  string
		board []string
		hand  []string
		want  int
	}{
		{"with a land to discard", append([]string{aeSix}, aeBlue...), []string{"Forest"}, 1},
		{"with none", append([]string{aeSix}, aeBlue...), nil, 0},
		{"beside Muldrotha", append([]string{aeSix, aeMuldrotha}, aeBlue...), []string{"Forest"}, 1},
	} {
		for _, cfg := range []Config{PlayAllConfig(), PlayConfig()} {
			sc, _, o := aeScen(t, cfg, tc.board, "grave", aeDrifter, tc.hand...)
			if cfg.OfferAll == 0 {
				sc.s.pl[0].pool[kop.U] = 3 // gorge's planner plans no retrace cast
				for m := sc.s.ctrlM[0]; m.any(); m = m.rest() {
					sc.s.perms[m.first()].flags |= pfTapped
				}
			}
			evoke, _ := aeCasts(sc, o)
			if len(evoke) != tc.want {
				t.Errorf("%s (cfg %d): evoke offered %d times, want %d", tc.name, sc.s.cfg, len(evoke), tc.want)
				continue
			}
			if tc.want == 0 {
				continue
			}
			aePlay(t, tc.name, sc, evoke[0])
			wantHand := 0 + 2 // Nulldrifter draws two
			if tc.name == "beside Muldrotha" {
				wantHand++
			}
			if int(sc.s.pl[0].handN) != wantHand || !sc.inGrave(o) {
				t.Errorf("%s (cfg %d): hand %d want %d, zone %d", tc.name, sc.s.cfg, sc.s.pl[0].handN, wantHand, sc.s.objs[o].zone)
			}
		}
	}
}
