package dirac

import (
	"slices"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestPlayKickPayments: a cast an effect makes offers its kicker for what the
// play surface can pay, and the kicked cast then completes (CR 601.2f-h).
func TestPlayKickPayments(t *testing.T) {
	burst := "Burst Lightning"
	for _, c := range []struct {
		name, card string
		board      []string
		want       bool
	}{
		{"four lands", burst, []string{"Forest", "Forest", "Forest", "Forest"}, true},
		{"three lands", burst, []string{"Forest", "Forest", "Forest"}, false},
		{"Tower's sacrifice", burst, []string{"Phyrexian Tower", "Basking Broodscale", "Forest", "Forest"}, true},
		{"Tower's sacrifice, two creatures", burst, []string{"Phyrexian Tower", "Basking Broodscale", "Party Thrasher", "Forest", "Forest"}, true},
		{"Tower, nothing to sacrifice", burst, []string{"Phyrexian Tower", "Forest", "Forest"}, false},
		{"Tower taps once", burst, []string{"Phyrexian Tower", "Basking Broodscale", "Forest"}, false},
		{"the sacrificed creature's own mana first", burst, []string{"Phyrexian Tower", "Llanowar Elves", "Swamp"}, true},
		{"the sacrificed creature has no mana", burst, []string{"Phyrexian Tower", "Basking Broodscale", "Swamp"}, false},
		{"convoke", burst, []string{"Party Thrasher", "Basking Broodscale", "Forest", "Forest"}, true},
		{"convoke, one short", burst, []string{"Party Thrasher", "Basking Broodscale", "Forest"}, false},
		{"Tower's {B}{B} is no {C}", "Voidpouncer", []string{"Phyrexian Tower", "Basking Broodscale", "Forest"}, false},
		{"{C} beside Tower's {B}{B}", "Voidpouncer", []string{"Phyrexian Tower", "Basking Broodscale", "Snow-Covered Wastes"}, true},
	} {
		t.Run(c.name, func(t *testing.T) {
			cfg := PlayAllConfig()
			cfg.NoElide = true
			sc, _ := offerScen(t, cfg, c.board, []string{c.card}, nil)
			s, k := sc.s, sc.k
			var d Decision
			s.StepInto(&d)
			o := s.pl[0].hand[0]
			if c.board[0] == "Party Thrasher" {
				s.place(o, kop.ZoneExile, false) // it grants convoke to spells cast from exile
			}
			s.prio = 0
			s.beginCast(k, o, castFree, 0)
			s.bld().kickAsk = true
			s.StepInto(&d)
			got := false
			if s.FeatPlayKickAsk() {
				var cp State
				cp.CopyFrom(s)
				var e Decision
				cp.StepInto(&e)
				if e.N != d.N {
					t.Errorf("a copy asks %v, want %v", e.Options[:e.N], d.Options[:d.N])
				}
				got = d.Options[d.N-1].Mode() == 1
			}
			if got != c.want {
				t.Fatalf("kicker offered: %v, want %v", got, c.want)
			}
			if !got {
				return
			}
			u := s.undos
			s.Apply(d.Options[d.N-1])
			for i := 0; i < 20; i++ {
				if s.StepInto(&d); d.Kind == DkPriority || d.Kind == DkNone {
					break
				}
				s.Apply(d.Options[0])
			}
			if s.undos != u || s.g.stalled != 0 {
				t.Errorf("the kicked cast did not complete")
			}
		})
	}
}

// TestPlayKickSacrificeIsChosen: a kicker paid while another effect resolves asks which creature to sacrifice, also where the
// creature's own mana is needed first (CR 605.3a, 701.21a); it lists only those whose sacrifice completes the cast.
func TestPlayKickSacrificeIsChosen(t *testing.T) {
	for _, c := range []struct {
		name, card string
		board      []string
		want       []string // the creatures asked about; none: no question
	}{
		// cast free, kicked Burst Lightning costs {4} and kicked Voidpouncer {2}{C}
		{"any creature", "Burst Lightning", []string{"Phyrexian Tower", "Llanowar Elves", "Nightshade Dryad", "Party Thrasher"}, []string{"Llanowar Elves", "Nightshade Dryad", "Party Thrasher"}},
		{"only with its own mana", "Burst Lightning", []string{"Phyrexian Tower", "Llanowar Elves", "Nightshade Dryad"}, []string{"Llanowar Elves", "Nightshade Dryad"}},
		{"one that pays", "Voidpouncer", []string{"Phyrexian Tower", "Nightshade Dryad"}, []string{"Nightshade Dryad"}},
		{"a Spawn makes a mana, then {C}: no creature is needed", "Burst Lightning", []string{"Phyrexian Tower", "Infestation Sage", "Path of Annihilation", "Basking Broodscale", offerSpawn}, []string{}},
		{"the same without a Tower", "Burst Lightning", []string{"Forest", "Path of Annihilation", "Basking Broodscale", offerSpawn}, []string{}},
		{"the same beside a Tower that taps for {C}", "Burst Lightning", []string{"Phyrexian Tower", "Plains", offerSpawn, "Path of Annihilation"}, []string{}},
		{"the Tower takes the one creature as well", "Burst Lightning", []string{"Phyrexian Tower", "Infestation Sage", offerSpawn, "Path of Annihilation"}, []string{"Infestation Sage"}},
		{"the same, one short", "Burst Lightning", []string{"Path of Annihilation", "Basking Broodscale", offerSpawn}, nil},
		{"none can", "Burst Lightning", []string{"Phyrexian Tower", "Basking Broodscale", "Party Thrasher"}, nil},
	} {
		for pick := range max(len(c.want), 1) {
			cfg := PlayAllConfig()
			cfg.NoElide = true
			if notSolver(cfg, strings.HasPrefix(c.name, "a Spawn makes a mana")) { // (it asks: a Sage may go for the Spawn)
				continue
			}
			sc, id := offerScen(t, cfg, c.board, []string{c.card}, nil)
			s, k := sc.s, sc.k
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				s.perms[m.first()].flags &^= pfTapped | pfSick
			}
			var d Decision
			s.StepInto(&d)
			s.beginCast(k, s.pl[0].hand[0], castFree, 0)
			s.bld().kickAsk = true
			s.StepInto(&d)
			if offered := s.FeatPlayKickAsk() && d.Options[d.N-1].Mode() == 1; offered != (c.want != nil) {
				t.Fatalf("%s: kicker offered %v", c.name, offered)
			} else if !offered {
				continue
			}
			u := s.undos
			s.Apply(d.Options[d.N-1])
			var asked []string
			chosen := NoObj
			for range 20 {
				if s.StepInto(&d); d.Kind == DkPriority || d.Kind == DkNone {
					break
				}
				a := d.Options[0]
				if d.Sub == ChCostSacrifice {
					for _, o := range d.Options[:d.N] {
						asked = append(asked, k.t.Cards[s.objs[Obj(o.Source())].card].Name)
					}
					a = d.Options[pick]
					chosen = Obj(a.Source())
				}
				s.Apply(a)
			}
			want := c.want
			if len(want) == 1 {
				want = nil // nothing to choose
				for m := s.ctrlM[0]; m.any(); m = m.rest() {
					if s.cardAt(m.first()) == id[c.want[0]] {
						t.Errorf("%s: %s was not sacrificed", c.name, c.want[0])
					}
				}
			}
			if !slices.Equal(asked, want) {
				t.Fatalf("%s: asked about %v, want %v", c.name, asked, want)
			}
			if s.undos != u || s.g.stalled != 0 {
				t.Errorf("%s: sacrificing %d did not complete the cast", c.name, pick)
			}
			if chosen != NoObj && s.objs[chosen].zone == kop.ZoneBattlefield {
				t.Errorf("%s: the chosen creature is still there", c.name)
			}
		}
	}
}

// TestPlayKickSacrificesNoMoreThanNeeded: a kicker that untapped sources pay costs no Eldrazi Spawn, though one could make mana twice.
func TestPlayKickSacrificesNoMoreThanNeeded(t *testing.T) {
	for _, c := range []struct {
		card  string
		board []string
		gone  int
	}{
		{"Grow from the Ashes", []string{"Phyrexian Tower", "Path of Annihilation", "Basking Broodscale", offerSpawn}, 0},
		{"Burst Lightning", []string{"Phyrexian Tower", "Path of Annihilation", "Basking Broodscale", offerSpawn, offerSpawn, offerSpawn}, 2},
	} {
		sc, _ := offerScen(t, PlayAllConfig(), c.board, []string{c.card}, nil)
		s, k := sc.s, sc.k
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		var d Decision
		s.StepInto(&d)
		s.beginCast(k, s.pl[0].hand[0], castFree, 0)
		s.bld().kickAsk = true
		s.StepInto(&d)
		had := s.ctrlM[0].count()
		s.Apply(d.Options[d.N-1])
		for range 20 {
			if s.StepInto(&d); d.Kind == DkPriority || d.Kind == DkNone {
				break
			}
			s.Apply(d.Options[0])
		}
		if gone := had - s.ctrlM[0].count(); gone > c.gone {
			t.Errorf("kicked %s cost %d permanents, want at most %d", c.card, gone, c.gone)
		}
	}
}
