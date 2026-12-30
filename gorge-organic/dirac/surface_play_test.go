package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestSurfacePlayCasts: the play surface (PlayConfig) offers, and the kernel
// pays and resolves, the casts gorge's payment planner never prices, which the
// autopay surface leaves out while no mana floats: an either-or additional
// cost (Eaten Alive), an {X} cost (Goblin Negotiation, Wildwood Scourge) and a
// target-conditional reduction (Luminous Rebuke). Before exp 160 the a-line
// models trained and the arena played on the autopay surface, where these
// cards could not be cast (Eaten Alive: 16 offers in 27,076 main-phase
// decisions it was held with six untapped lands).
func TestSurfacePlayCasts(t *testing.T) {
	cases := []struct {
		card, land string
		lands      int
		oppTapped  bool
		removes    bool // the opponent's creature leaves the battlefield
	}{
		{"Eaten Alive", "Swamp", 1, false, true},      // sacrifices the caster's own creature
		{"Eaten Alive", "Swamp", 4, false, true},      // either part
		{"Luminous Rebuke", "Plains", 2, true, true},  // {1}{W} against a tapped creature
		{"Luminous Rebuke", "Plains", 5, false, true}, // the full {4}{W}
		{"Goblin Negotiation", "Mountain", 3, false, true},
		{"Wildwood Scourge", "Forest", 3, false, false},
	}
	for _, c := range cases {
		for _, surface := range []Surface{SurfaceAutopay, SurfacePlay} {
			deck := []cardset.Entry{{Name: c.card, Count: 1}, {Name: "Burglar Rat", Count: 2}, {Name: c.land, Count: 8}}
			set := cardsettest.Set(t, "fdn")
			tbl, _, _, err := set.Matchup(deck, deck)
			if err != nil {
				t.Fatal(err)
			}
			id := map[string]CardID{}
			for i := range tbl.Cards {
				id[tbl.Cards[i].Name] = CardID(i)
			}
			cfg := LockstepConfig(surface)
			cfg.NoElide = true
			sc := newScenTableLib(t, tbl, id[c.land], cfg)
			for i := 0; i < c.lands; i++ {
				sc.perm(id[c.land], 0)
			}
			sc.perm(id["Burglar Rat"], 0)
			opp := sc.perm(id["Burglar Rat"], 1)
			if c.oppTapped {
				sc.s.perms[sc.slot(opp)].flags |= pfTapped
			}
			spell := sc.hand(id[c.card], 0)

			offered := false
			d := sc.s.Step()
			for i := 0; i < int(d.N); i++ {
				if a := d.Options[i]; a.Kind() == AkCast && a.Source() == TCode(spell) {
					offered = true
					sc.s.Apply(a)
					break
				}
			}
			if surface == SurfaceAutopay {
				if offered {
					t.Logf("%s with %d %s: the autopay surface offers it now", c.card, c.lands, c.land)
				}
				continue
			}
			if !offered {
				t.Fatalf("%s with %d %s: not offered on the play surface: %v", c.card, c.lands, c.land, d.Options[:d.N])
			}
			for i := 0; i < 40 && sc.s.objs[spell].zone == kop.ZoneStack || i == 0; i++ {
				d := sc.s.Step()
				if d.Kind == DkNone {
					break
				}
				a := d.Options[0]
				switch {
				case d.Kind == DkChoose && d.Sub == ChX:
					a = d.Options[d.N-1] // the largest X
				case d.Kind == DkTarget:
					for j := 0; j < int(d.N); j++ {
						if d.Options[j].Target() == TCode(opp) {
							a = d.Options[j]
						}
					}
				}
				sc.s.Apply(a)
			}
			sc.s.Step() // state-based actions (lethal damage) run as the next decision is posed
			if z := sc.s.objs[spell].zone; z == kop.ZoneHand || z == kop.ZoneStack {
				t.Fatalf("%s with %d %s: did not resolve (zone %d)", c.card, c.lands, c.land, z)
			}
			if c.removes && sc.onBF(opp) {
				t.Errorf("%s with %d %s: the opponent's creature is still on the battlefield", c.card, c.lands, c.land)
			}
			if !c.removes && !sc.onBF(spell) {
				t.Errorf("%s: not on the battlefield after resolving", c.card)
			}
		}
	}
}

// TestSurfacePlayMuldrotha pins the cast whose payment the kernel's bare rules
// census could not find (PlayConfig's note): Dreadwing Scavenger ({1}{U}{B})
// cast from the graveyard through Muldrotha, the Gravetide with Dismal
// Backwater and two Thornwood Falls. The play surface offers it and pays it.
func TestSurfacePlayMuldrotha(t *testing.T) {
	deck := []cardset.Entry{{Name: "Muldrotha, the Gravetide", Count: 1}, {Name: "Dreadwing Scavenger", Count: 1}, {Name: "Dismal Backwater", Count: 1}, {Name: "Thornwood Falls", Count: 2}, {Name: "Swamp", Count: 8}}
	set := cardsettest.Set(t, "fdn")
	tbl, _, _, err := set.Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for i := range tbl.Cards {
		id[tbl.Cards[i].Name] = CardID(i)
	}
	cfg := PlayConfig()
	cfg.NoElide = true
	sc := newScenTableLib(t, tbl, id["Swamp"], cfg)
	sc.perm(id["Muldrotha, the Gravetide"], 0)
	for _, n := range []string{"Dismal Backwater", "Thornwood Falls", "Thornwood Falls"} {
		sc.s.perms[sc.slot(sc.perm(id[n], 0))].flags &^= pfTapped
	}
	sc.s.step = kop.StepMain1
	dw := sc.obj(id["Dreadwing Scavenger"], 0)
	sc.s.place(dw, kop.ZoneGraveyard, false)
	d := sc.s.Step()
	cast := false
	for i := 0; i < int(d.N); i++ {
		if a := d.Options[i]; a.Kind() == AkCast && a.Source() == TCode(dw) {
			sc.s.Apply(a)
			cast = true
			break
		}
	}
	if !cast {
		t.Fatalf("Dreadwing Scavenger through Muldrotha not offered: %v", d.Options[:d.N])
	}
	for i := 0; i < 10 && sc.s.objs[dw].zone != kop.ZoneBattlefield; i++ {
		d := sc.s.Step()
		if d.Kind == DkNone {
			break
		}
		sc.s.Apply(d.Options[0])
	}
	if !sc.onBF(dw) {
		t.Fatalf("Dreadwing Scavenger did not resolve (zone %d)", sc.s.objs[dw].zone)
	}
}

// TestSurfacePlayAltAddPayableOnly: on the play surface Eaten Alive's
// either-or ask lists only the parts that can be paid. With five Swamps ({B} plus {3}{B}) and
// no creature of its own the caster is asked nothing about sacrificing
// (gorge's shape, LockstepConfig, still lists "Sacrifice 1 creature", whose
// answer undoes the cast).
func TestSurfacePlayAltAddPayableOnly(t *testing.T) {
	deck := []cardset.Entry{{Name: "Eaten Alive", Count: 1}, {Name: "Burglar Rat", Count: 2}, {Name: "Swamp", Count: 8}}
	for _, play := range []bool{false, true} {
		set := cardsettest.Set(t, "fdn")
		tbl, _, _, err := set.Matchup(deck, deck)
		if err != nil {
			t.Fatal(err)
		}
		id := map[string]CardID{}
		for i := range tbl.Cards {
			id[tbl.Cards[i].Name] = CardID(i)
		}
		cfg := LockstepConfig(SurfaceFull)
		if play {
			cfg = PlayConfig()
		}
		cfg.NoElide = true
		sc := newScenTableLib(t, tbl, id["Swamp"], cfg)
		for i := 0; i < 5; i++ {
			sc.perm(id["Swamp"], 0)
		}
		sc.perm(id["Burglar Rat"], 1)
		spell := sc.hand(id["Eaten Alive"], 0)
		d := sc.s.Step()
		cast := false
		for i := 0; i < int(d.N); i++ {
			if a := d.Options[i]; a.Kind() == AkCast && a.Source() == TCode(spell) {
				sc.s.Apply(a)
				cast = true
				break
			}
		}
		if !cast {
			t.Fatalf("play=%v: Eaten Alive not offered with five Swamps", play)
		}
		parts := -1
		for i := 0; i < 10; i++ {
			d = sc.s.Step()
			if d.Kind == DkChoose && d.Sub == ChAltAdd {
				parts = int(d.N)
				break
			}
			if d.Kind != DkTarget {
				break
			}
			sc.s.Apply(d.Options[0])
		}
		want := 2
		if play {
			want = 1
		}
		if parts != want {
			t.Errorf("play=%v: the either-or ask lists %d parts, want %d", play, parts, want)
		}
	}
}
