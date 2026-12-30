package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// keepHandCast has seat 0 cast Burnished Hart {3} from lands with rest in hand, and returns the lands left untapped.
func keepHandCast(t *testing.T, keep uint8, lands, rest []string) map[string]int {
	t.Helper()
	deck := []cardset.Entry{{Name: "Burnished Hart", Count: 4}, {Name: "Stab", Count: 4}, {Name: "Slagstorm", Count: 4}, {Name: "Vampire Gourmand", Count: 4},
		{Name: "Plains", Count: 8}, {Name: "Swamp", Count: 8}, {Name: "Mountain", Count: 8}}
	set := cardsettest.Set(t, "fdn")
	tbl, da, _, err := set.Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for _, c := range da {
		id[tbl.Cards[c].Name] = c
	}
	sc := newScenTableLib(t, tbl, id["Plains"], Config{NoElide: true, KeepHand: keep})
	at := map[string][]Obj{}
	for _, n := range lands {
		at[n] = append(at[n], sc.perm(id[n], 0))
	}
	hart := sc.hand(id["Burnished Hart"], 0)
	for _, n := range rest {
		sc.hand(id[n], 0)
	}
	sc.do(t, AkCast, TCode(hart), scAny)
	sc.s.Step() // pays
	left := map[string]int{}
	for n, os := range at {
		for _, o := range os {
			if sc.s.perms[sc.slot(o)].flags&pfTapped == 0 {
				left[n]++
			}
		}
	}
	return left
}

// TestKeepHand: the reserve key keeps the Mountain for Slagstorm's two red pips, which one land cannot pay, and strands
// Stab; KeepHand keeps the Swamp. The other seat's bit changes nothing, and neither does the switch when no card of the
// hand can be saved.
func TestKeepHand(t *testing.T) {
	lands := []string{"Plains", "Plains", "Swamp", "Mountain"}
	for _, c := range []struct {
		keep uint8
		rest []string
		want string
	}{
		{0, []string{"Stab", "Slagstorm"}, "Mountain"},
		{2, []string{"Stab", "Slagstorm"}, "Mountain"},
		{1, []string{"Stab", "Slagstorm"}, "Swamp"},
		{0, []string{"Slagstorm"}, "Mountain"},
		{1, []string{"Slagstorm"}, "Mountain"},
		{1, []string{"Slagstorm", "Stab"}, "Swamp"},
	} {
		left := keepHandCast(t, c.keep, lands, c.rest)
		if len(left) != 1 || left[c.want] != 1 {
			t.Errorf("keep %b hand %v: left %v, want one %s", c.keep, c.rest, left, c.want)
		}
	}
}

// TestKeepHandAbility (exp 314): Basking Broodscale {1}{G} from two Forests and two Plains with Ajani Fells the
// Godsire {3}{W}{W} in hand. The old keys keep both Plains for Ajani and strand Broodscale's own {1}{G}: Adapt 1.
func TestKeepHandAbility(t *testing.T) {
	deck := []cardset.Entry{{Name: "Basking Broodscale", Count: 4}, {Name: "Ajani Fells the Godsire", Count: 4}, {Name: "Plains", Count: 16}, {Name: "Forest", Count: 16}}
	set := cardsettest.Set(t, "fdnblbmh3")
	tbl, da, _, err := set.Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for _, c := range da {
		id[tbl.Cards[c].Name] = c
	}
	for keep, want := range [2]int{0, 1} { // Forests left
		sc := newScenTableLib(t, tbl, id["Plains"], Config{NoElide: true, KeepHand: uint8(keep)})
		f := []Obj{sc.perm(id["Forest"], 0), sc.perm(id["Forest"], 0)}
		sc.perm(id["Plains"], 0)
		sc.perm(id["Plains"], 0)
		b := sc.hand(id["Basking Broodscale"], 0)
		sc.hand(id["Ajani Fells the Godsire"], 0)
		sc.do(t, AkCast, TCode(b), scAny)
		sc.s.Step() // pays
		n := 0
		for _, o := range f {
			if sc.s.perms[sc.slot(o)].flags&pfTapped == 0 {
				n++
			}
		}
		if n != want {
			t.Errorf("KeepHand %d: %d Forests left, want %d", keep, n, want)
		}
	}
}

// TestKeepHandOwnLand: Rogue's Passage ({4}, {T}) makes mana itself, so its ability is never counted as payable from its own mana.
func TestKeepHandOwnLand(t *testing.T) {
	deck := []cardset.Entry{{Name: "Rogue's Passage", Count: 4}, {Name: "Plains", Count: 16}, {Name: "Burnished Hart", Count: 4}}
	set := cardsettest.Set(t, "fdn")
	tbl, da, _, err := set.Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for _, c := range da {
		id[tbl.Cards[c].Name] = c
	}
	sc := newScenTableLib(t, tbl, id["Plains"], Config{NoElide: true, KeepHand: 1})
	sc.perm(id["Rogue's Passage"], 0)
	for i := 0; i < 7; i++ {
		sc.perm(id["Plains"], 0)
	}
	pk := &planner{}
	sc.s.keepAbilities(sc.k, 0, pk, NoObj)
	if pk.keepAN != 0 {
		t.Errorf("%d abilities counted with Rogue's Passage alone, want 0", pk.keepAN)
	}
	sc.perm(id["Burnished Hart"], 0) // {3}, sacrifice: another cost part, left out
	pk = &planner{}
	sc.s.keepAbilities(sc.k, 0, pk, NoObj)
	if pk.keepAN != 0 {
		t.Errorf("%d abilities counted with a sacrifice cost, want 0", pk.keepAN)
	}
}

// TestKeepPays holds the key's count to a brute force over random boards and costs.
func TestKeepPays(t *testing.T) {
	r := uint64(328)
	rnd := func(n int) int {
		r = r*6364136223846793005 + 1442695040888963407
		return int(r>>33) % n
	}
	yes, no := 0, 0
	for i := 0; i < 20000; i++ {
		pk := &planner{nt: 1 + rnd(5)}
		var units []uint8
		for t := 0; t < pk.nt; t++ {
			ty := &pk.types[t]
			ty.mask, ty.n, ty.avail = uint8(1+rnd(31)), 1, uint8(rnd(3))
			ty.k = uint8(rnd(int(ty.avail) + 1))
			for j := ty.k; j < ty.avail; j++ {
				units = append(units, ty.mask)
			}
		}
		var c kop.ManaCost
		c.Generic = uint8(rnd(3))
		for j := rnd(4); j > 0; j-- {
			c.Pips[rnd(5)]++
		}
		if rnd(3) == 0 {
			c.Hyb[0] = kop.ColorMask(3)
		}
		pk.keepCard(&c)
		want := 0
		if bruteUnits(&c, units) {
			want = 1
			yes++
		} else {
			no++
		}
		if got := pk.keepPays(pk.keep[:pk.keepN]); got != want {
			t.Fatalf("board %d: %d, want %d (units %v cost %+v)", i, got, want, units, c)
		}
	}
	if yes < 1000 || no < 1000 {
		t.Fatalf("one-sided boards: %d payable, %d not", yes, no)
	}
}

// bruteUnits tries every assignment of c's pips to units.
func bruteUnits(c *kop.ManaCost, units []uint8) bool {
	var pips []uint8
	for i, n := range c.Pips {
		for ; n > 0; n-- {
			pips = append(pips, 1<<i)
		}
	}
	for _, h := range c.Hyb {
		if h != 0 {
			pips = append(pips, uint8(h))
		}
	}
	if len(pips)+int(c.Generic) > len(units) {
		return false
	}
	var f func(i int, used uint32) bool
	f = func(i int, used uint32) bool {
		if i == len(pips) {
			return true
		}
		for j, m := range units {
			if used>>j&1 == 0 && m&pips[i] != 0 && f(i+1, used|1<<j) {
				return true
			}
		}
		return false
	}
	return f(0, 0)
}
