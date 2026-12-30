package dirac

import (
	"maps"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

type keepBoard struct {
	name     string
	set      string // the card set; "" is fdn
	cast     string
	sources  []string
	hand     []string
	foeTurn  bool           // cast on the other player's turn
	mayLand  bool           // the turn's land is still to play
	old, now map[string]int // the sources left untapped by gorge's rule and by KeepBest
}

func init() { DebugKeepMenu = func(e any) { panic(e) } } // a failed look at the menu fails the test

func left(names ...string) map[string]int {
	m := map[string]int{}
	for _, n := range names {
		m[n]++
	}
	return m
}

var keepBoards = []keepBoard{
	{name: "Stab stays castable", cast: "Battlesong Berserker", sources: []string{"Island", "Island", "Swamp", "Mountain", "Swiftwater Cliffs"},
		hand: []string{"Stab", "Arcane Epiphany"}, old: left("Swiftwater Cliffs"), now: left("Swamp")},
	{name: "either of two cards", cast: "Campus Guide", sources: []string{"Island", "Swamp", "Dismal Backwater"},
		hand: []string{"Fleeting Distraction", "Stab"}, old: left("Dismal Backwater"), now: left("Dismal Backwater")},
	{name: "both of two cards", cast: "Elementalist Adept", sources: []string{"Island", "Swamp", "Dismal Backwater", "Rugged Highlands"},
		hand: []string{"Fleeting Distraction", "Stab"}, old: left("Dismal Backwater", "Rugged Highlands"), now: left("Swamp", "Dismal Backwater")},
	{name: "two cards of one colour", cast: "Erudite Wizard", sources: []string{"Forest", "Forest", "Forest", "Island", "Island"},
		hand: []string{"Giant Growth", "Llanowar Elves"}, now: left("Forest", "Forest")},
	{name: "one land for each of two colours", cast: "Gnarlid Colony", sources: []string{"Forest", "Forest", "Swamp", "Mountain"},
		hand: []string{"Stab", "Courageous Goblin"}, now: left("Swamp", "Mountain")},
	{name: "the card it can pay, not the dear one", cast: "Burglar Rat", sources: []string{"Island", "Swamp", "Swamp"},
		hand: []string{"Bigfin Bouncer", "Stab"}, now: left("Swamp")},
	{name: "on the other player's turn a creature can't be cast", cast: "Brineborn Cutthroat", sources: []string{"Island", "Swamp", "Forest"},
		hand: []string{"Llanowar Elves", "Stab"}, foeTurn: true, now: left("Swamp")},
	{name: "a Swamp still to play", cast: "Gnarlid Colony", sources: []string{"Island", "Swamp", "Forest"},
		hand: []string{"Fleeting Distraction", "Stab", "Swamp"}, mayLand: true, now: left("Island")},
	{name: "the mana creature taps for a card", cast: "Gnarlid Colony", sources: []string{"Llanowar Elves", "Forest", "Swamp"},
		hand: []string{"Stab"}, now: left("Swamp")},
	{name: "and stays up for nothing", cast: "Gnarlid Colony", sources: []string{"Llanowar Elves", "Forest", "Swamp"},
		now: left("Llanowar Elves")},
	{name: "Lotus makes three of one colour, not a mix", set: "edh", cast: "Arcane Signet", sources: []string{"Plains", "Island", "Gilded Lotus"},
		hand: []string{"Brainstorm", "Swords to Plowshares", "Llanowar Elves"}, now: left("Plains", "Island")},
	{name: "a painland's colours", set: "edh", cast: "Sol Ring", sources: []string{"Plains", "Underground River"},
		hand: []string{"Brainstorm"}, now: left("Underground River")},
	{name: "a land that makes two mana", set: "edh", cast: "Arcane Signet", sources: []string{"Plains", "Plains", "Simic Growth Chamber"},
		hand: []string{"Growth Spiral"}, now: left("Simic Growth Chamber")},
	{name: "a land to cycle for {G}{U}{R}", set: "fdnblbmh3", cast: "Campus Guide", sources: []string{"Island", "Mountain", "Forest", "Plains", "Swamp"},
		hand: []string{"Bountiful Landscape"}, now: left("Island", "Mountain", "Forest")},
	{name: "white for the kicker too", set: "fdnblbmh3", cast: "Gnarlid Colony", sources: []string{"Forest", "Plains", "Plains", "Island", "Swamp", "Swamp", "Mountain"},
		hand: []string{"Expel the Unworthy"}, now: left("Plains", "Plains", "Island", "Swamp", "Mountain")},
	{name: "varied colours with an empty hand", cast: "Campus Guide", sources: []string{"Forest", "Forest", "Forest", "Island"},
		now: left("Forest", "Island")},
}

// pay casts b's spell under cfg and returns the sources left untapped.
func (b *keepBoard) pay(t *testing.T, cfg Config, prep func(*State)) map[string]int {
	t.Helper()
	var deck []cardset.Entry
	seen := map[string]bool{}
	for _, n := range append(append([]string{b.cast, "Plains"}, b.sources...), b.hand...) {
		if !seen[n] {
			seen[n] = true
			deck = append(deck, cardset.Entry{Name: n, Count: 4})
		}
	}
	deck[1].Count = 40
	set := b.set
	if set == "" {
		set = "fdn"
	}
	tbl, da, _, err := cardsettest.Set(t, set).Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for _, c := range da {
		id[tbl.Cards[c].Name] = c
	}
	cfg.NoElide = true
	sc := newScenTableLib(t, tbl, id["Plains"], cfg)
	at := map[Obj]string{}
	for _, n := range b.sources {
		o := sc.perm(id[n], 0)
		sc.s.perms[sc.slot(o)].flags &^= pfTapped // the two-colour lands enter tapped
		at[o] = n
	}
	first := sc.hand(id[b.cast], 0)
	for _, n := range b.hand {
		sc.hand(id[n], 0)
	}
	if !b.mayLand {
		sc.s.pl[0].landsPlayed = 1
	}
	if b.foeTurn {
		sc.s.active, sc.s.g.exBase, sc.s.step = 1, 1, kop.StepEnd
	}
	if prep != nil {
		prep(sc.s)
	}
	sc.do(t, AkCast, TCode(first), scAny)
	sc.s.Step() // pays
	m := map[string]int{}
	for o, n := range at {
		if sc.s.perms[sc.slot(o)].flags&pfTapped == 0 {
			m[n]++
		}
	}
	return m
}

// TestKeepBest pays for one spell on boards where one payment is right.
func TestKeepBest(t *testing.T) {
	for _, b := range keepBoards {
		t.Run(b.name, func(t *testing.T) {
			if got := b.pay(t, Config{KeepBest: 1}, nil); !maps.Equal(got, b.now) {
				t.Errorf("left %v, want %v", got, b.now)
			}
			old := b.pay(t, Config{}, nil)
			if b.old != nil && !maps.Equal(old, b.old) {
				t.Errorf("gorge's rule left %v, want %v", old, b.old)
			}
			t.Logf("gorge's rule left %v", old)
			if got := b.pay(t, Config{KeepBest: 2}, nil); !maps.Equal(got, old) {
				t.Errorf("the other seat's bit changed the payment: left %v, not %v", got, old)
			}
			if got := b.pay(t, Config{KeepBest: 3}, (*State).ClearKeepBest); !maps.Equal(got, old) {
				t.Errorf("after ClearKeepBest: left %v, not %v", got, old)
			}
		})
	}
}

// TestKeepBestAbility: Basking Broodscale {1}{G} from two Forests and two Plains, Ajani Fells the Godsire {3}{W}{W} in hand. A
// Forest must stay for the Broodscale's own {1}{G} ability.
func TestKeepBestAbility(t *testing.T) {
	deck := []cardset.Entry{{Name: "Basking Broodscale", Count: 4}, {Name: "Ajani Fells the Godsire", Count: 4}, {Name: "Plains", Count: 16}, {Name: "Forest", Count: 16}}
	tbl, da, _, err := cardsettest.Set(t, "fdnblbmh3").Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for _, c := range da {
		id[tbl.Cards[c].Name] = c
	}
	sc := newScenTableLib(t, tbl, id["Plains"], Config{NoElide: true, KeepBest: 1})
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
	if n != 1 {
		t.Errorf("%d Forests left, want 1", n)
	}
}

// TestKeepBestValue holds value to a brute force: every set of plays wanted, every way to make each and every way to pay.
func TestKeepBestValue(t *testing.T) {
	r := uint64(171)
	rnd := func(n int) int {
		r = r*6364136223846793005 + 1442695040888963407
		return int(r>>33) % n
	}
	split := 0 // boards where the plays compete
	for i := 0; i < 4000; i++ {
		type way struct {
			c kop.ManaCost
			w int
		}
		var plays [][]way
		var opts []keepOption
		for j := 1 + rnd(4); j > 0; j-- {
			var ways []way
			o := keepOption{q: uint8(1 + rnd(3))}
			for v := 1 + rnd(3)/2; v > 0; v-- {
				c := kop.ManaCost{Generic: uint8(rnd(3))}
				for k := rnd(3); k > 0; k-- {
					c.Pips[rnd(5)]++
				}
				if rnd(4) == 0 {
					c.Hyb[0] = kop.ColorMask(1 + rnd(31))
				}
				y := keepWay{w: uint8(1 + rnd(8))}
				if !y.setCost(&c) {
					t.Fatalf("cost %+v refused", c)
				}
				ways = append(ways, way{c, int(y.w)})
				o.ways = append(o.ways, y)
			}
			plays, opts = append(plays, ways), append(opts, o)
		}
		kb := &keepBest{memo: map[keepMana]int{}}
		kb.choose(slices.Clone(opts))
		kb.sum()
		pk := &planner{kb: kb}
		var units, twice []uint8 // the sources of one mana, and of two mana of one colour
		for j := rnd(6); j > 0; j-- {
			m, n := uint8(1+rnd(31)), uint8(1)
			if rnd(6) == 0 && len(twice) < 2 {
				n = 2
				twice = append(twice, m)
			} else {
				units = append(units, m)
			}
			pk.types[pk.nt] = utype{mask: m, n: n, avail: 1}
			pk.nt++
		}
		// most is the best that the plays from g on add, of those in a, to what sum already owes
		var most func(a, g int, sum kop.ManaCost, hyb []uint8) int
		most = func(a, g int, sum kop.ManaCost, hyb []uint8) int {
			if !keepBruteTwice(sum, hyb, units, twice) {
				return -1000
			}
			if g == len(plays) {
				return 0
			}
			best := most(a, g+1, sum, hyb)
			if a>>g&1 != 0 {
				for _, y := range plays[g] {
					c, h := sum, hyb
					c.Generic += y.c.Generic
					for k, n := range y.c.Pips {
						c.Pips[k] += n
					}
					if y.c.Hyb[0] != 0 {
						h = append(slices.Clone(hyb), uint8(y.c.Hyb[0]))
					}
					best = max(best, y.w+most(a, g+1, c, h))
				}
			}
			return best
		}
		want, all := 0, 0
		for a := 1; a < 1<<len(plays); a++ {
			p, w := 1, 0
			for g := range plays {
				if a>>g&1 != 0 {
					p *= int(opts[g].q)
					top := 0
					for _, y := range plays[g] {
						top = max(top, y.w)
					}
					w += top
				} else {
					p *= 4 - int(opts[g].q)
				}
			}
			want += p * most(a, 0, kop.ManaCost{}, nil)
			all += p * w
		}
		if got := kb.value(pk.keepSupplies(new([keepSups]keepMana))); got != want {
			t.Fatalf("board %d: value %d, want %d (units %v twice %v plays %+v)", i, got, want, units, twice, plays)
		}
		if want > 0 && want < all {
			split++
		}
	}
	if split < 1000 {
		t.Fatalf("only %d boards where some plays can be paid and some can't", split)
	}
}

// keepBrutePays is bruteUnits with any number of hybrid pips.
func keepBrutePays(c kop.ManaCost, hyb, units []uint8) bool {
	if len(hyb) == 0 {
		return bruteUnits(&c, units)
	}
	for j, m := range units {
		if m&hyb[0] != 0 {
			rest := append(append([]uint8{}, units[:j]...), units[j+1:]...)
			if keepBrutePays(c, hyb[1:], rest) {
				return true
			}
		}
	}
	return false
}

// keepBruteTwice tries every colour for each source of twice.
func keepBruteTwice(c kop.ManaCost, hyb, units, twice []uint8) bool {
	if len(twice) == 0 {
		return keepBrutePays(c, hyb, units)
	}
	for m := twice[0]; m != 0; m &= m - 1 {
		if keepBruteTwice(c, hyb, append(append([]uint8{}, units...), m&-m, m&-m), twice[1:]) {
			return true
		}
	}
	return false
}
