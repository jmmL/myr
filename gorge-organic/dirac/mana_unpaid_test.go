package dirac

import (
	"fmt"
	"math/bits"
	"slices"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

func manaWord(c kop.ManaCost) string {
	s := ""
	if c.Generic > 0 {
		s = fmt.Sprint(c.Generic)
	}
	for i, n := range c.Pips {
		s += strings.Repeat("WUBRGC"[i:i+1], int(n))
	}
	for _, h := range c.Hyb {
		if h != 0 {
			s += fmt.Sprintf("(%d)", h)
		}
	}
	return s
}

// TestUnpaidPlays: what each way costs and lacks, held against the engine's own offers with that mana floating.
func TestUnpaidPlays(t *testing.T) {
	for _, c := range []struct {
		card, board, want string
	}{
		{"Expel the Unworthy", "Plains Plains Plains Plains", "3WW needs 1"},
		{"Expel the Unworthy", "Plains Plains Plains Plains Plains", ""},
		{"Expel the Unworthy", "Plains Island Island Island", "3WW needs W"},
		{"Expel the Unworthy", "Plains Island Island Island Island", "3WW needs W"},
		{"Gnarlid Colony", "Swamp Island Forest Bloom Tender", "3GG needs 1"}, // Bloom Tender makes one mana, {G}
		{"Revitalizing Repast", "Plains Mountain Island", "(20) needs (20)"},  // {B/G}
		{"Glasswing Grace", "Island Island Island Island Island", "3(5)(5) needs (5)(5)"},
		{"Consign to Memory", "Island", "1U needs 1"}, // Replicate {1}
	} {
		t.Run(c.card+" with "+c.board, func(t *testing.T) {
			perms := []string{"Plains"}
			for _, n := range strings.SplitAfter(c.board, " ") {
				if n = strings.TrimSpace(n); n == "Tender" {
					perms[len(perms)-1] = "Bloom Tender"
				} else {
					perms = append(perms, n)
				}
			}
			deck := []cardset.Entry{{Name: "Plains", Count: 40}, {Name: "Gnarlid Colony", Count: 4}}
			for _, n := range append([]string{c.card, "Nulldrifter"}, perms[1:]...) {
				if !slices.ContainsFunc(deck, func(e cardset.Entry) bool { return e.Name == n }) {
					deck = append(deck, cardset.Entry{Name: n, Count: 4})
				}
			}
			tbl, da, _, err := cardsettest.Set(t, "fdnblbmh3").Matchup(deck, deck)
			if err != nil {
				t.Fatal(err)
			}
			id := map[string]CardID{}
			for _, x := range da {
				id[tbl.Cards[x].Name] = x
			}
			sc := newScenTableLib(t, tbl, id["Plains"], Config{NoElide: true})
			for _, n := range perms[1:] {
				sc.s.perms[sc.slot(sc.perm(id[n], 0))].flags &^= pfTapped | pfSick
			}
			sc.perm(id["Gnarlid Colony"], 1)
			o := sc.hand(id[c.card], 0)
			if c.card == "Consign to Memory" {
				sc.crimeStackSpell(id["Nulldrifter"], 1) // a colorless spell to counter
			}
			d := sc.s.Step()
			before := new(State)
			before.CopyFrom(sc.s)
			var got []string
			un := sc.s.UnpaidPlays(d.Options[:d.N], func(x Obj) bool { return x == o }, new(Decision), nil)
			if !before.SameGame(sc.s) {
				t.Error("the look changed the game")
			}
			for _, u := range un {
				got = append(got, manaWord(u.Cost)+" needs "+manaWord(u.Missing))
				for less := range 2 { // the engine offers the way with the missing mana, and not with one less
					x := new(State)
					x.CopyFrom(sc.s)
					pool := &x.pl[0].pool
					pool[kop.C] += u.Missing.Generic
					last := kop.C
					for k, n := range u.Missing.Pips {
						if pool[k] += n; n > 0 {
							last = k
						}
					}
					for _, h := range u.Missing.Hyb {
						if h != 0 {
							last = bits.TrailingZeros8(uint8(h))
							pool[last]++
						}
					}
					pool[last] -= uint8(less)
					var rich Decision
					x.StepInto(&rich)
					if slices.Contains(rich.Options[:rich.N], u.Act) != (less == 0) {
						t.Errorf("%s: offered %v with %d less than is missing", got[len(got)-1], less != 0, less)
					}
				}
			}
			if strings.Join(got, "; ") != c.want {
				t.Errorf("got %q, want %q", strings.Join(got, "; "), c.want)
			}
		})
	}
}
