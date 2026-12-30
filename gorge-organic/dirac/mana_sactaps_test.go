package dirac

import (
	"fmt"
	"slices"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

const (
	stDryad = "Nightshade Dryad"
	stMul   = "Muldrotha, the Gravetide"
	stSage  = "Sage of the Unknowable"
	stArena = "Arena of Glory"
)

// stPlay is one play on a small board: a cast from the hand, from the graveyard by the leave of a permanent, or an ability.
type stPlay struct {
	card  string
	leave string // the permanent that lets it be cast from the graveyard; "act": card's own ability
}

// stScen is a board with that play, everything untapped and able to tap but for the permanents at sick (board positions).
func stScen(t *testing.T, p stPlay, board []string, sick func(i int) bool) (s *State, id map[string]CardID, a Action, ok bool) {
	t.Helper()
	var hand, grave []string
	switch p.leave {
	case "act":
	case "":
		hand = []string{p.card}
	default:
		hand, grave = []string{"Forest"}, []string{p.card}
	}
	cfg := PlayAllConfig()
	cfg.NoElide = true
	cfg.KeepHand = 3
	sc, id := offerScen(t, cfg, board, hand, grave)
	s = sc.s
	var order [MaxPerm]Slot
	for i, sl := range order[:s.battlefieldOrder(0, s.ctrlM[0], order[:], 0)] {
		s.perms[sl].flags &^= pfTapped | pfSick
		if sick != nil && sick(i) {
			s.perms[sl].flags |= pfSick
		}
	}
	var d Decision
	a, ok = offeredAction(s, &d, func(a Action) bool {
		if a.Kind() == AkPass || a.Kind() == AkPlayLand || int(a.Source()) >= MaxObj || s.objs[Obj(a.Source())].card != id[p.card] {
			return false
		}
		return a.Kind() == AkActivate == (p.leave == "act")
	})
	return s, id, a, ok
}

// stDone plays a on a copy with random answers and reports whether it was completed.
func stDone(s *State, a Action, pick func(n int) int) bool {
	w := stEnd(s, a, pick)
	return w.undos == s.undos && w.g.stalled == 0 && w.sp > s.sp
}

// stEnd is a copy of s after the play a, its questions answered by pick.
func stEnd(s *State, a Action, pick func(n int) int) *State {
	w := new(State)
	w.CopyFrom(s)
	w.Apply(a)
	var d Decision
	for range 80 {
		w.StepInto(&d)
		if d.Kind == DkPriority || d.Kind == DkNone || w.undos != s.undos {
			break
		}
		w.Apply(d.Options[pick(int(d.N))])
	}
	return w
}

// TestCreatureTapsThenGoesToTheTower: a creature can tap for its own mana and then be sacrificed to Phyrexian Tower for the same
// play (CR 605.3a, 701.21a), and what it allowed or counted for before the sacrifice stands (CR 601.2a, 601.2f).
func TestCreatureTapsThenGoesToTheTower(t *testing.T) {
	const breya, coram, imskir, drowner, artisan, sire = "Breya, Etherium Shaper", "Coram, the Undertaker", "Imskir Iron-Eater",
		"Drowner of Truth", "Fiend Artisan", "Sire of Seven Deaths" // {W}{U}{B}{R}, {1}{B}{R}{G}, {6}{B}{R}, {5}{G/U}{G/U}, {B/G}{B/G}, {7}
	const titania, archdruid, tender, kami = "Priest of Titania", "Elvish Archdruid", "Bloom Tender", "Kami of Jealous Thirst" // the last {4}{B}
	for _, tc := range []struct {
		name  string
		play  stPlay
		board []string
		want  bool
	}{
		{"any colour, beside mana filters", stPlay{card: breya}, []string{selfTower, stArena, "Mountain", stArena, "Archway of Innovation", "Forest", stDryad}, true},
		{"no blue", stPlay{card: breya}, []string{selfTower, stArena, "Mountain", stArena, "Forest", "Forest", stDryad}, false},
		{"four green", stPlay{card: imskir}, []string{selfTower, "Barbarian Ring", "Fanatic of Rhonas", stMul, "Forest"}, true},
		{"the creature gives retrace", stPlay{coram, "Six"}, []string{stArena, selfTower, "Forest", "Six"}, true},
		{"no red", stPlay{coram, "Six"}, []string{"Plains", selfTower, "Forest", "Six"}, false},
		{"the creature permits the cast", stPlay{"Serra Angel", stMul}, []string{"Plains", "Forest", selfTower, stMul, "Plains"}, true},
		{"one land short", stPlay{"Serra Angel", stMul}, []string{"Plains", selfTower, stMul, "Plains"}, false},
		{"Elves that count each other", stPlay{card: drowner}, []string{titania, selfTower, "Mountain", archdruid}, true},
		{"one Elf", stPlay{card: drowner}, []string{titania, selfTower, "Mountain", "Mountain"}, false},
		{"one mana of each colour", stPlay{card: coram}, []string{"Plains", selfTower, stArena, stArena, stArena, tender, "Mountain"}, true},
		{"hybrid pips from the Tower", stPlay{card: artisan}, []string{selfTower, "Paradise Druid", "Plains", stArena, "Archway of Innovation", stArena, stArena}, true},
		{"hybrid pips of two colours", stPlay{card: drowner}, []string{selfTower, "Archway of Innovation", "Plains", "Mountain", "Forest", stSage}, true},
		{"mana for colourless spells", stPlay{card: sire}, []string{"Archway of Innovation", stSage, "Forest", "Forest", selfTower, "Island"}, true},
		{"not for an Angel", stPlay{card: "Serra Angel"}, []string{"Plains", "Plains", stSage, selfTower}, false},
		{"emerge made cheaper by the creature", stPlay{card: "Herigast, Erupting Nullkite"}, []string{"It That Heralds the End", offerTreasure, offerTreasure, "Scrawling Crawler", selfTower}, true},
		{"one red short", stPlay{card: "Herigast, Erupting Nullkite"}, []string{"It That Heralds the End", offerTreasure, "Plains", "Scrawling Crawler", selfTower}, false},
		{"emerge with what gives it, another to the Tower", stPlay{card: "Wurmcoil Larva"}, []string{selfTower, "Herigast, Erupting Nullkite", "Emrakul, the World Anew"}, true},
		{"emerge with a creature that tapped for mana", stPlay{card: "Mogg Mob"}, []string{"Herigast, Erupting Nullkite", ccPath, offerSpawn, offerSpawn}, true},
		{"a spell that is cheap at the creature that tapped", stPlay{card: "Luminous Rebuke"}, []string{"Plains", stDryad, "Serra Angel", selfTower}, false},
		{"the same spell in full", stPlay{card: "Luminous Rebuke"}, []string{"Forest", stDryad, "Forest", selfTower}, true},
		{"the creature leaves a Treasure", stPlay{card: "Obstinate Gargoyle"}, []string{selfTower, "Gleaming Barrier", "Swamp"}, true},
		{"the same, beside one that makes spells cheaper", stPlay{card: "Bulk Up"}, []string{selfTower, "Gleaming Barrier", "Mocking Sprite", "Swamp", "Swamp"}, true},
		{"a Treasure is not enough", stPlay{card: "Serra Angel"}, []string{selfTower, "Gleaming Barrier", "Swamp"}, false},
		{"a cheaper hybrid spell", stPlay{card: "Bloodsoaked Insight"}, []string{selfTower, "Archmage of Runes", "Plains", "Plains", "Plains", "Plains"}, true},
		{"mana for abilities", stPlay{kami, "act"}, []string{kami, "Swamp", selfTower, "Forest", stSage}, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s, _, a, ok := stScen(t, tc.play, tc.board, nil)
			if ok != tc.want {
				t.Fatalf("offered %v, want %v", ok, tc.want)
			}
			r := coverRNG(1)
			for range 5 {
				if ok && !stDone(s, a, r.n) {
					t.Fatal("offered and taken back")
				}
			}
		})
	}
}

// stPool is mana, W U B R G C.
type stPool [6]uint8

// stMakes lists what permanent n of p0 can make by itself, each entry one way, with every permanent of the board still there.
func stMakes(s *State, k *prep, p stPlay, path bool, n string) (out []stPool) {
	one := func(cs string, m uint8) {
		for _, c := range cs {
			var x stPool
			x[strings.IndexRune("WUBRGC", c)] = m
			out = append(out, x)
		}
	}
	elves, big := uint8(0), false
	var seen kop.ColorMask
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		c := &k.t.Cards[s.cardAt(m.first())]
		if slices.Contains([]string{"Llanowar Elves", "Priest of Titania", "Elvish Archdruid", "Paradise Druid", "Bloom Tender"}, c.Name) {
			elves++
		}
		big = big || s.isCreature(k, m.first()) && s.power(k, m.first()) >= 4
		seen |= c.Colors
	}
	switch n {
	case "Swamp":
		one("B", 1)
	case "Island", "Archway of Innovation":
		one("U", 1)
	case "Plains":
		one("W", 1)
	case "Forest", "Llanowar Elves":
		one("G", 1)
	case "Mountain", stArena: // (the Arena's {R}, {T}: {R}{R} makes no more than its {R} and the land that pays for it)
		one("R", 1)
	case stDryad:
		one("WUBRGC", 1)
	case "Paradise Druid":
		one("WUBRG", 1)
	case "Snapping Voidcraw":
		one("C", 2)
	case "Fanatic of Rhonas":
		if one("G", 1); big {
			one("G", 4)
		}
	case "Priest of Titania", "Elvish Archdruid":
		one("G", elves)
	case stSage:
		if p.leave == "act" || p.card == "Sire of Seven Deaths" || p.card == "Drowner of Truth" {
			one("C", 1)
		}
	case "Bloom Tender":
		var x stPool
		for c := range 5 {
			x[c] = uint8(seen) >> c & 1
		}
		out = append(out, x)
	}
	if path && slices.Contains([]string{"Snapping Voidcraw", "Thief of Existence", selfAzlask, offerSpawn}, n) {
		one("WUBRG", 1)
	}
	return out
}

// stPays: pool pays cost.
func stPays(pool stPool, cost *kop.ManaCost, hyb int) bool {
	if hyb < len(cost.Hyb) && cost.Hyb[hyb] != 0 {
		for c := range 6 {
			if uint8(cost.Hyb[hyb])>>c&1 != 0 && pool[c] > 0 {
				left := pool
				left[c]--
				if stPays(left, cost, hyb+1) {
					return true
				}
			}
		}
		return false
	}
	rest := 0
	for c, n := range pool {
		if n < cost.Pips[c] {
			return false
		}
		rest += int(n - cost.Pips[c])
	}
	return rest >= int(cost.Generic)
}

// stCanPay works out whether cost can be paid on this board by trying everything: every source makes its mana first, which is never
// worse, then Phyrexian Tower taps for {C} or takes a creature that is left.
func stCanPay(s *State, id map[string]CardID, p stPlay, board []string, cost *kop.ManaCost) bool {
	k := s.k()
	type state struct {
		pool stPool
		left bool // a creature
	}
	all := map[state]bool{{}: true}
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		sl := m.first()
		n, creature := k.t.Cards[s.cardAt(sl)].Name, s.isCreature(k, sl)
		if s.cardAt(sl) == id[offerSpawn] {
			n = offerSpawn
		}
		ways := []stPool{{}}
		if !creature || s.perms[sl].flags&pfSick == 0 {
			ways = append(ways, stMakes(s, k, p, slices.Contains(board, ccPath), n)...)
		}
		next := map[state]bool{}
		for x := range all {
			for _, w := range ways {
				y := x
				for c := range w {
					y.pool[c] += w[c]
				}
				if n == offerSpawn { // sacrificed for its own {C}
					z := y
					z.pool[5]++
					next[z] = true
				}
				y.left = y.left || creature
				next[y] = true
			}
		}
		all = next
	}
	for x := range all {
		if x.left {
			y := x.pool
			if y[2] += 2; stPays(y, cost, 0) {
				return true
			}
		}
		if x.pool[5]++; stPays(x.pool, cost, 0) {
			return true
		}
	}
	return false
}

// TestTowerPlaysByBruteForce compares the menu with stCanPay on random boards with Phyrexian Tower: each play is offered when it can
// be paid for and not else, and never taken back. TAPSAC_BOARDS and TAPSAC_SEED play more (30,000 boards, 27 Dec 2026).
func TestTowerPlaysByBruteForce(t *testing.T) {
	makers := []string{stDryad, "Paradise Druid", "Snapping Voidcraw", "Fanatic of Rhonas", "Priest of Titania", "Elvish Archdruid", "Bloom Tender",
		"Llanowar Elves", offerSpawn, "Thief of Existence", stSage}
	lands := []string{"Swamp", "Island", "Plains", "Forest", "Mountain", stArena, stArena, stArena, "Archway of Innovation"}
	others := []string{"Serra Angel", "Savannah Lions", ccPath, stMul}
	plays := []stPlay{{card: "Breya, Etherium Shaper"}, {card: "Coram, the Undertaker"}, {card: "Serra Angel"}, {card: "Vampire Nighthawk"}, {card: "Omo, Queen of Vesuva"},
		{card: "Fiend Artisan"}, {card: "Drowner of Truth"}, {card: "Necrodominance"}, {card: stMul}, {card: "Sire of Seven Deaths"},
		{"Coram, the Undertaker", "Six"}, {"Breya, Etherium Shaper", "Six"}, {"Vampire Nighthawk", "Six"}, {"Coram, the Undertaker", stMul}, {"Serra Angel", stMul},
		{"Kami of Jealous Thirst", "act"}, {selfAzlask, "act"}, {"Mild-Mannered Librarian", "act"}}
	r := coverRNG(uint64(coverEnv("TAPSAC_SEED", 5)))
	offered := 0
	for g := range coverEnv("TAPSAC_BOARDS", 360) {
		p := plays[g%len(plays)]
		board := []string{selfTower}
		add := func(n string) {
			if n != stMul || p.card != n && !slices.Contains(board, n) { // legendary
				board = slices.Insert(board, r.n(len(board)+1), n)
			}
		}
		if p.leave == "act" {
			add(p.card)
		} else if p.leave != "" {
			add(p.leave)
		}
		for range r.n(3) {
			add(makers[r.n(len(makers))])
		}
		if r.n(3) == 0 {
			add(others[r.n(len(others))])
		}
		for range 1 + r.n(5) {
			add(lands[r.n(len(lands))])
		}
		s, id, a, ok := stScen(t, p, board, func(int) bool { return r.n(6) == 0 })
		cost := stCost(s, id, p)
		where := fmt.Sprintf("board %d: %v on %v", g, p, board)
		if want := stCanPay(s, id, p, board, &cost); ok != want {
			t.Errorf("%s: offered %v, want %v", where, ok, want)
			continue
		}
		for range 6 {
			if ok && !stDone(s, a, r.n) {
				t.Errorf("%s: taken back", where)
				break
			}
		}
		if ok {
			offered++
		}
	}
	if offered == 0 {
		t.Error("no play was offered")
	}
}

// stCost is the printed mana cost of play p.
func stCost(s *State, id map[string]CardID, p stPlay) kop.ManaCost {
	c := &s.k().t.Cards[id[p.card]]
	if p.leave == "act" {
		for i := range c.Abilities {
			if c.Abilities[i].Kind == kop.AbActivated {
				return c.Abilities[i].Cost.Mana
			}
		}
	}
	return c.Cost
}

// TestTowerPaysWithManaOfAnyType: a card that may be cast from exile with mana of any type takes the Tower's {B}{B} for its blue
// (CR 609.4b), also when the creature sacrificed made it cheaper.
func TestTowerPaysWithManaOfAnyType(t *testing.T) {
	const card = "Dire Downdraft" // {3}{U}
	cfg := PlayAllConfig()
	cfg.NoElide = true
	cfg.KeepHand = 3
	for _, tc := range []struct {
		board     []string
		any, want bool
	}{
		{[]string{selfTower, "Mocking Sprite", "Swamp"}, true, true},
		{[]string{selfTower, "Mocking Sprite", "Swamp"}, false, false},
		{[]string{selfTower, "Mocking Sprite", "Island"}, false, true},
		{[]string{selfTower, "Mocking Sprite"}, true, false},
		{[]string{selfTower, "Savannah Lions", "Swamp", "Swamp"}, true, true},
	} {
		sc, id := offerScen(t, cfg, tc.board, []string{"Forest"}, []string{card})
		s := sc.s
		s.k().gen.anyMayKind = true // (no card of this table brings such a permission)
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		o := NoObj
		for i := range s.objs {
			if s.objs[i].card == id[card] && s.objs[i].zone == kop.ZoneGraveyard {
				o = Obj(i)
			}
		}
		s.place(o, kop.ZoneExile, false)
		may := mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0, turn: mayWord(s.turn)}
		if tc.any {
			may.kind = kop.MayPlayAnyType
		}
		*s.mayAt(int(s.g.nmay)) = may
		s.g.nmay++
		var d Decision
		a, ok := offeredAction(s, &d, func(a Action) bool { return a.Kind() != AkPass && Obj(a.Source()) == o })
		if ok != tc.want {
			t.Errorf("%v, any type %v: offered %v, want %v", tc.board, tc.any, ok, tc.want)
		}
		r := coverRNG(1)
		if ok && !stDone(s, a, r.n) {
			t.Errorf("%v, any type %v: offered and taken back", tc.board, tc.any)
		}
	}
}
