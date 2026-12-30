package dirac

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
)

// untappedOffer is one play that must, or must not, be on the menu from untapped permanents.
// The expected results come from the printed cards, not from the other engine: a play both
// engines leave out passes every lockstep check.
type untappedOffer struct {
	name            string
	bf, hand, grave []string
	card            string
	want            bool
}

// untappedSeat deals seat 0 the probe's permanents (untapped, not summoning sick), hand and
// graveyard, and returns the object of its card.
func untappedSeat(t *testing.T, set cardset.Set, cfg Config, p untappedOffer) (*scen, Obj) {
	t.Helper()
	deck := []cardset.Entry{{Name: "Plains", Count: 1}}
	for _, n := range slices.Concat(p.bf, p.hand, p.grave) {
		if !slices.ContainsFunc(deck, func(e cardset.Entry) bool { return e.Name == n }) {
			deck = append(deck, cardset.Entry{Name: n, Count: 1})
		}
	}
	tbl, da, _, err := set.Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for _, c := range da {
		id[tbl.Cards[c].Name] = c
	}
	sc := newScenTableLib(t, tbl, id["Plains"], cfg)
	src := NoObj
	for _, n := range p.bf {
		sc.s.perms[sc.slot(sc.perm(id[n], 0))].flags &^= pfTapped | pfSick
	}
	for _, n := range p.hand {
		if o := sc.hand(id[n], 0); n == p.card {
			src = o
		}
	}
	for _, n := range p.grave {
		if o := sc.grave(id[n], 0, 1)[0]; n == p.card && src == NoObj {
			src = o
		}
	}
	return sc, src
}

// offeredFor is the first option of d that plays o.
func offeredFor(d Decision, o Obj) (Action, bool) {
	for i := 0; i < int(d.N); i++ {
		if a := d.Options[i]; a.Kind() != AkPass && a.Source() == TCode(o) {
			return a, true
		}
	}
	return 0, false
}

const (
	unRosheen = "Rosheen, Roaring Prophet"
	unGoyf    = "Nethergoyf"
	unPhoenix = "Detective's Phoenix"
)

// TestLastMH3CardsOfferedFromUntapped: the plays of Rosheen, Nethergoyf and Detective's
// Phoenix are on the bot's menu before any mana floats.
func TestLastMH3CardsOfferedFromUntapped(t *testing.T) {
	set := cardsettest.Set(t, "fdnblbmh3")
	three := []string{"Swamp", "Swamp", "Swamp"}
	for _, p := range []untappedOffer{
		{name: "rosheen_alone_pays_kozileks_command", bf: []string{unRosheen}, hand: []string{"Kozilek's Command"}, card: "Kozilek's Command", want: true},
		{name: "rosheen_pays_no_card_without_x", bf: []string{unRosheen}, hand: []string{"Meltdown", "Campus Guide"}, card: "Campus Guide"},
		{name: "escape_four_types", bf: three, grave: []string{unGoyf, "Juggernaut", "Island", "Boltwave"}, card: unGoyf, want: true},
		{name: "escape_two_types", bf: three, grave: []string{unGoyf, "Island", "Boltwave"}, card: unGoyf},
		{name: "escape_land_short", bf: three[:2], grave: []string{unGoyf, "Juggernaut", "Island", "Boltwave"}, card: unGoyf},
		{name: "escape_krrik_pays_life", bf: []string{"Swamp", "Swamp", "K'rrik, Son of Yawgmoth"}, grave: []string{unGoyf, "Juggernaut", "Island", "Boltwave"}, card: unGoyf, want: true},
		{name: "phoenix_evidence_six", bf: []string{"Mountain", "Bark-Knuckle Boxer"}, grave: []string{unPhoenix, "Juggernaut", "Bark-Knuckle Boxer"}, card: unPhoenix, want: true},
		{name: "phoenix_evidence_five", bf: []string{"Mountain", "Bark-Knuckle Boxer"}, grave: []string{unPhoenix, "Vampire Nighthawk", "Bark-Knuckle Boxer"}, card: unPhoenix},
		{name: "phoenix_no_creature", bf: []string{"Mountain"}, grave: []string{unPhoenix, "Juggernaut", "Bark-Knuckle Boxer"}, card: unPhoenix},
	} {
		t.Run(p.name, func(t *testing.T) {
			sc, src := untappedSeat(t, set, PlayAllConfig(), p)
			if _, got := offeredFor(sc.s.Step(), src); got != p.want {
				t.Fatalf("%s offered: %v, want %v", p.card, got, p.want)
			}
		})
	}
}

// TestRosheenManaRaisesX: with a Mountain and Rosheen untapped, Meltdown ({X}{R}) is castable
// with X = 2 for each other X card in hand (the Mountain pays {R}, each revealed card {C}{C};
// Meltdown itself may be revealed too), in both bot configurations.
func TestRosheenManaRaisesX(t *testing.T) {
	set := cardsettest.Set(t, "fdnblbmh3")
	for name, cfg := range map[string]Config{"play": PlayConfig(), "playall": PlayAllConfig()} {
		for others, hand := range [][]string{{"Meltdown"}, {"Meltdown", "Exsanguinate"}, {"Meltdown", "Exsanguinate", "Nyxborn Hydra"}} {
			sc, src := untappedSeat(t, set, cfg, untappedOffer{bf: []string{unRosheen, "Mountain"}, hand: hand, card: "Meltdown"})
			a, ok := offeredFor(sc.s.Step(), sc.s.perms[0].obj)
			if !ok {
				t.Fatalf("%s: Rosheen's ability is not offered", name)
			}
			sc.s.Apply(a)
			d := sc.s.Step()
			for d.Kind != DkPriority { // reveal every card: never the pass that ends the reveal early
				pick := d.Options[0]
				for i := 0; i < int(d.N); i++ {
					if d.Options[i].Source() != 0 {
						pick = d.Options[i]
					}
				}
				sc.s.Apply(pick)
				d = sc.s.Step()
			}
			a, ok = offeredFor(d, src)
			if !ok {
				t.Fatalf("%s: Meltdown is not offered beside Rosheen's mana", name)
			}
			sc.s.Apply(a)
			if x, want := int(sc.s.Step().N)-1, 2*(others+1); x != want {
				t.Errorf("%s: with %d other X cards Meltdown's X goes to %d, want %d", name, others, x, want)
			}
		}
	}
	// No card to reveal: tapping Rosheen would make nothing, and is not offered.
	sc, _ := untappedSeat(t, set, PlayConfig(), untappedOffer{bf: []string{unRosheen, "Mountain"}, hand: []string{"Campus Guide"}, card: "Campus Guide"})
	if a, ok := offeredFor(sc.s.Step(), sc.s.perms[0].obj); ok && a.Kind() == AkActivate {
		t.Error("Rosheen's ability is offered with no X card in hand")
	}
}
