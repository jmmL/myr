package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// wheelScen casts Wheel of Potential with Pinnacle Monk in hand and energy {E}
// saved up, pays all the energy and exiles the hand. The Monk comes back with
// player 0 at priority.
func wheelScen(t *testing.T, energy uint8) (*scen, Obj, map[string]CardID) {
	t.Helper()
	sc, id := offerScen(t, PlayAllConfig(), []string{"Mountain", "Mountain", "Mountain"}, []string{"Wheel of Potential", "Pinnacle Monk"}, nil)
	s := sc.s
	s.g.energy[0] = energy
	var wheel, monk Obj
	for i := 0; i < int(s.pl[0].handN); i++ {
		switch o := s.pl[0].hand[i]; s.objs[o].card {
		case id["Wheel of Potential"]:
			wheel = o
		case id["Pinnacle Monk"]:
			monk = o
		}
	}
	d := s.Step()
	cast := false
	for i := 0; i < int(d.N) && !cast; i++ {
		if a := d.Options[i]; a.Kind() == AkCast && a.Source() == TCode(wheel) {
			s.Apply(a)
			cast = true
		}
	}
	if !cast {
		t.Fatal("Wheel of Potential is not offered")
	}
	for i := 0; i < 20; i++ {
		d = s.Step()
		if s.objs[wheel].zone == kop.ZoneGraveyard {
			break
		}
		a := d.Options[0] // pass; "exile your hand"
		if d.N > 2 {      // the energy to pay: all of it
			a = d.Options[d.N-1]
		}
		s.Apply(a)
	}
	if s.objs[wheel].zone != kop.ZoneGraveyard || s.objs[monk].zone != kop.ZoneExile || s.Energy(0) != 0 {
		t.Fatalf("the Wheel did not resolve as planned: Wheel in zone %d, Monk in zone %d, %d energy left", s.objs[wheel].zone, s.objs[monk].zone, s.Energy(0))
	}
	return sc, monk, id
}

// TestWheelOfPotentialBackLand: with seven {E} paid, "you may play cards you own
// exiled this way" covers a modal double-faced card's back land (CR 712.11b,
// 712.12), and the land enters as that face. With six paid nothing may be played.
func TestWheelOfPotentialBackLand(t *testing.T) {
	sc, monk, id := wheelScen(t, 3)
	d := sc.s.Step()
	if got := landPlays(&d, monk); len(got) != 0 {
		t.Fatalf("six energy paid: land plays %v, want none", got)
	}
	sc, monk, id = wheelScen(t, 4)
	d = sc.s.Step()
	if got := landPlays(&d, monk); len(got) != 1 || got[0] != 1 {
		t.Fatalf("seven energy paid: land plays %v, want the back face once", got)
	}
	sc.s.Apply(MakeAction(AkPlayLand, TCode(monk), 0, 1))
	for i := 0; i < 4 && sc.s.pl[0].landsPlayed == 0; i++ { // "you may pay 3 life"
		d = sc.s.Step()
		sc.s.Apply(d.Options[0])
	}
	if back := sc.k.t.Cards[id["Pinnacle Monk"]].Faces[1]; !sc.onBF(monk) || sc.s.objs[monk].card != back || sc.s.pl[0].landsPlayed != 1 {
		t.Fatalf("the back land is not on the battlefield as the turn's land (zone %d, card %d, want %d, %d lands played)", sc.s.objs[monk].zone, sc.s.objs[monk].card, back, sc.s.pl[0].landsPlayed)
	}
}

// TestFilteredGrantBackLand: a permission that names the cards it admits gives a
// back land only when the land itself is one of them. Wheel of Potential's own
// grant is made here as printed, then for creature cards only (as Vivien,
// Champion of the Wilds has it).
func TestFilteredGrantBackLand(t *testing.T) {
	for _, creatures := range []bool{false, true} {
		sc, id := offerScen(t, PlayAllConfig(), nil, []string{"Pinnacle Monk", "Wheel of Potential"}, nil)
		s, tbl := sc.s, sc.k.t
		var in kop.Instr
		for _, ab := range tbl.Cards[id["Wheel of Potential"]].Abilities {
			for _, x := range ab.Prog {
				if x.Op == kop.OpMayPlay {
					in = x
				}
			}
		}
		if in.F == 0 {
			t.Fatal("the Wheel's permission names no cards: this test checks nothing")
		}
		if creatures {
			in.F = 0
			for i := 1; i < len(tbl.Filters) && in.F == 0; i++ {
				if tbl.Filters[i] == (kop.Filter{Types: kop.TCreature}) {
					in.F = kop.FilterID(i)
				}
			}
			if in.F == 0 {
				t.Fatal("no plain creature filter in the table")
			}
		}
		o := s.pl[0].hand[0]
		if s.objs[o].card != id["Pinnacle Monk"] {
			t.Fatal("the hand's first card is not Pinnacle Monk")
		}
		s.detach(o)
		s.place(o, kop.ZoneExile, false)
		s.g.rem[0], s.g.nrem = o, 1
		if s.mayPlayRemembered(sc.k, &in, 0); s.g.nmay != 1 {
			t.Fatalf("creatures only %v: %d permissions, want 1", creatures, s.g.nmay)
		}
		want := 1
		if creatures {
			want = 0
		}
		d := s.Step()
		if got := landPlays(&d, o); len(got) != want {
			t.Errorf("creatures only %v: land plays %v, want %d", creatures, got, want)
		}
	}
}
