package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// CheckReplayFaults is TestReplayFaultsKernel's kernel side: the situations in
// which a recorded game showed the kernel and gorge parting, each alone.
func CheckReplayFaults(t *testing.T, tbl *kop.Table, id map[string]CardID) {
	fresh := func(t *testing.T) *scen { return newScenTableLib(t, tbl, id["Island"], Config{NoElide: true}) }

	// An "unless you pay" or ward fee taps a hybrid-fee filter land for the
	// colour the fee still owes, not for its lowest one or its plain {C}.
	for _, tc := range []struct {
		name  string
		lands []string
		fee   kop.ManaCost
	}{
		{"heath BB from a Swamp", []string{"Swamp", "Fetid Heath"}, cost(0, kop.B, kop.B)},
		{"heath BB from a Plains", []string{"Plains", "Fetid Heath"}, cost(0, kop.B, kop.B)},
		{"heath WW from a Swamp", []string{"Swamp", "Fetid Heath"}, cost(0, kop.W, kop.W)},
		{"cairns RRRR from three Mountains", []string{"Mountain", "Mountain", "Mountain", "Graven Cairns"}, cost(0, kop.R, kop.R, kop.R, kop.R)},
	} {
		t.Run("fee/"+tc.name, func(t *testing.T) {
			sc := fresh(t)
			for _, n := range tc.lands {
				sc.s.perms[sc.slot(sc.perm(id[n], 0))].flags &^= pfTapped
			}
			fee := tc.fee
			if _, short := sc.s.payWindow(sc.k, 0, &fee, false); short || sc.s.pl[0].pool != ([kop.NumManaKinds]uint8{}) {
				t.Fatalf("%v paying %v: short %v, pool left %v; want the fee paid exactly", tc.lands, tc.fee.Pips, short, sc.s.pl[0].pool)
			}
		})
	}

	// CR 708.2a: a face-down permanent has no mana cost, so its last-known mana
	// value is 0 to an effect summing what was sacrificed.
	t.Run("sacrificed face-down mana value", func(t *testing.T) {
		for _, down := range []bool{false, true} {
			sc, want := fresh(t), 3
			var sl Slot
			if down {
				sl, want = sc.s.enterFaceDown(sc.k, sc.obj(id["Branchsnap Lorian"], 0), 0, kop.MorphMorph), 0
			} else {
				sl = sc.slot(sc.perm(id["Branchsnap Lorian"], 0))
			}
			sc.s.remLKAdd(sc.k, sl, kop.SacSumMV)
			if got := sc.s.remLKIPT(); got != want {
				t.Errorf("Branchsnap Lorian, face down %v: last-known mana value %d, want %d", down, got, want)
			}
		}
	})

	// CR 601.2c, 700.2: Confront the Past needs a planeswalker card of mana value
	// X in its caster's graveyard or a planeswalker an opponent controls. With
	// neither in reach it cannot be cast, whatever its other mode's X.
	t.Run("charm mode without a target", func(t *testing.T) {
		for _, tc := range []struct {
			swamps int
			opp    bool
			want   bool
		}{{2, false, false}, {4, false, true}, {2, true, true}} {
			sc := fresh(t)
			for range tc.swamps {
				sc.perm(id["Swamp"], 0)
			}
			sc.grave(id["Jace Beleren"], 0, 1)
			if tc.opp {
				sc.perm(id["Jace Beleren"], 1)
			}
			o := sc.hand(id["Confront the Past"], 0)
			if got := sc.castOffered(0, o); got != tc.want {
				t.Errorf("%d Swamps, Jace (mana value 3) in the graveyard, an opponent's Jace %v: cast offered %v, want %v", tc.swamps, tc.opp, got, tc.want)
			}
		}
	})

	// A pip ask counts the any-colour mana an energy payment makes (Solar
	// Transformer), not what a counter removed from the land makes (Vivid Meadow).
	t.Run("pip ask census", func(t *testing.T) {
		for _, tc := range []struct {
			card string
			want bool
		}{{"Solar Transformer", true}, {"Vivid Meadow", false}} {
			sc := fresh(t)
			sl := sc.slot(sc.perm(id[tc.card], 0))
			sc.s.perms[sl].flags &^= pfTapped
			sc.s.g.energy[0] = 3
			var av avail
			sc.s.availFor(sc.k, 0, &av)
			sc.s.widenPipCtrSecond(sc.k, 0, &av)
			red := cost(0, kop.R)
			if got := av.affords(&red, pipMaskOf(&red), 0); got != tc.want {
				t.Errorf("%s: the ask reaches {R}: %v, want %v", tc.card, got, tc.want)
			}
		}
	})
	// energyUnitPays: the {R} only Solar Transformer's energy ability makes,
	// not a {C} its plain one already pays, and not from a Transformer the cast
	// has committed (an improvise pick, withheld from s.occ).
	t.Run("energy unit", func(t *testing.T) {
		for _, tc := range []struct {
			name        string
			energy      uint8
			held, plain bool
			want        bool
		}{
			{"energy", 3, false, false, true},
			{"no energy", 0, false, false, false},
			{"committed", 3, true, false, false},
			{"already payable", 3, false, true, false},
		} {
			sc := fresh(t)
			sl := sc.slot(sc.perm(id["Solar Transformer"], 0))
			sc.s.perms[sl].flags &^= pfTapped
			sc.s.g.energy[0] = tc.energy
			red := cost(0, kop.R)
			if tc.plain {
				red = cost(0, kop.C)
			}
			if tc.held {
				sc.s.occ = sc.s.occ.without(sl)
			}
			before := sc.s.ctrlM[0]
			if got := sc.s.energyUnitPays(sc.k, 0, &red); got != tc.want {
				t.Errorf("%s: %v, want %v", tc.name, got, tc.want)
			}
			if sc.s.ctrlM[0] != before {
				t.Errorf("%s: the seat's mask was not put back", tc.name)
			}
		}
	})
}

// TestSpringheartNantukoFeeFromDuals: Springheart Nantuko's landfall "you may pay
// {1}{G}. If you do, create a token that's a copy of enchanted creature" is paid
// from two-colour lands whose green is not their first colour. It is the one
// coloured fee of this kind in Foundations, Bloomburrow and MH3; the window used
// to take each land's lowest colour, so the fee came up short and the copy was
// an Insect instead.
func TestSpringheartNantukoFeeFromDuals(t *testing.T) {
	set := cardsettest.Set(t, "fdnblbmh3")
	for _, lands := range [][]string{{"Forest", "Island"}, {"Thornwood Falls", "Island"}, {"Rugged Highlands", "Mountain"}, {"Thornwood Falls", "Thornwood Falls"}} {
		names := append([]string{"Springheart Nantuko", "Swamp", "Llanowar Elves"}, lands...)
		var deck []cardset.Entry
		seen := map[string]bool{}
		for _, n := range names {
			if !seen[n] {
				seen[n] = true
				deck = append(deck, cardset.Entry{Name: n, Count: 1})
			}
		}
		tbl, da, _, err := set.Matchup(deck, deck)
		if err != nil {
			t.Fatal(err)
		}
		id := map[string]CardID{}
		for _, c := range da {
			id[tbl.CardName(c)] = c
		}
		sc := newScenTableLib(t, tbl, id["Swamp"], Config{NoElide: true})
		elves := id["Llanowar Elves"]
		host := sc.perm(elves, 0)
		sc.s.perms[sc.slot(host)].flags |= pfTapped
		sc.wear(id["Springheart Nantuko"], host)
		for _, l := range lands {
			sc.s.perms[sc.slot(sc.perm(id[l], 0))].flags &^= pfTapped
		}
		drop := sc.hand(id["Swamp"], 0)
		copies := func() (n int) {
			for sl := range sc.s.perms {
				if sc.s.occ.has(Slot(sl)) && sc.s.cardAt(Slot(sl)) == elves {
					n++
				}
			}
			return n
		}
		played, paid := false, false
		sc.stepTo(t, 25, func() bool { return paid && copies() == 2 }, func(d *Decision) (Action, bool) {
			pass := d.Options[0]
			for _, a := range d.Options[:d.N] {
				switch {
				case !played && a.Kind() == AkPlayLand && a.Source() == TCode(uint8(drop)):
					played = true
					return a, true
				case d.Kind == DkChoose && (d.Sub == ChGenPay || d.Sub == ChGenPayMode) && a.Mode() == 1:
					paid = true
					return a, true
				case a.Kind() == AkPass:
					pass = a
				}
			}
			return pass, true
		})
		if !paid || copies() != 2 {
			t.Errorf("%v: fee asked for %v, %d Llanowar Elves after it, want 2", lands, paid, copies())
		}
	}
}
