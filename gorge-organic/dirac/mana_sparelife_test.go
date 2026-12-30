package dirac

import (
	"maps"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// spareSrc is one source as its card reads: the mana it makes without pain, and the mana it makes for 1 life or 1 damage
// (kop colour bits).
type spareSrc struct{ free, pain uint8 }

const (
	spW, spU, spB, spR, spG, spC = 1 << kop.W, 1 << kop.U, 1 << kop.B, 1 << kop.R, 1 << kop.G, 1 << kop.C
	spAny                        = spW | spU | spB | spR | spG
)

// spareSrcs are the sources in each pool of cards: MH3's only two that hurt, and the older painlands.
var spareSrcs = map[string]map[string]spareSrc{
	"fdnblbmh3": {
		"Swamp": {spB, 0}, "Island": {spU, 0}, "Forest": {spG, 0}, "Mountain": {spR, 0}, "Bloodfell Caves": {spB | spR, 0},
		"Barbarian Ring": {0, spR}, "Cephalid Coliseum": {0, spU},
	},
	"edh": {
		"Swamp": {spB, 0}, "Forest": {spG, 0}, "Mountain": {spR, 0}, "Canyon Slough": {spB | spR, 0},
		"Underground River": {spC, spU | spB}, "Karplusan Forest": {spC, spR | spG}, "Llanowar Wastes": {spC, spB | spG},
		"Talisman of Dominance": {spC, spU | spB}, "Sulfurous Springs": {spC, spB | spR},
	},
}

// spareLeast is the least life the sources cost to pay pips and generic (each makes one mana, each alternative is tried);
// -1 when they can't. From the card texts alone (CR 601.2g), not the engine's planner.
func spareLeast(ss []spareSrc, pips [kop.NumManaKinds]int, generic int) int {
	left := generic
	for _, n := range pips {
		left += n
	}
	if left == 0 {
		return 0
	}
	if len(ss) < left {
		return -1
	}
	best := spareLeast(ss[1:], pips, generic) // not tapped
	for c := range pips {
		pain := 0
		if ss[0].free&(1<<c) == 0 {
			if ss[0].pain&(1<<c) == 0 {
				continue
			}
			pain = 1
		}
		for _, asPip := range []bool{true, false} {
			p, g := pips, generic
			if asPip && p[c] > 0 {
				p[c]--
			} else if !asPip && g > 0 {
				g--
			} else {
				continue
			}
			if r := spareLeast(ss[1:], p, g); r >= 0 && (best < 0 || r+pain < best) {
				best = r + pain
			}
		}
	}
	return best
}

// sparePlay is a play of the random test: its mana, and what else it takes. The first X it asks for costs {x} each.
type sparePlay struct {
	set, name string
	kind      ActionKind
	pips      [kop.NumManaKinds]int
	generic   int
	x         int
	life      int      // life the play itself costs
	onBoard   bool     // an activated ability
	others    []string // on the battlefield too
}

var sparePlays = []sparePlay{
	{set: "fdnblbmh3", name: "Wildwood Scourge", kind: AkCast, pips: [kop.NumManaKinds]int{kop.G: 1}, x: 1},
	{set: "fdnblbmh3", name: "Goblin Negotiation", kind: AkCast, pips: [kop.NumManaKinds]int{kop.R: 2}, x: 1, others: []string{"Vampire Nighthawk"}},
	{set: "fdnblbmh3", name: "Vampire Nighthawk", kind: AkCast, pips: [kop.NumManaKinds]int{kop.B: 2}, generic: 1},
	{set: "fdnblbmh3", name: "Lunar Convocation", kind: AkActivate, pips: [kop.NumManaKinds]int{kop.B: 1}, generic: 1, life: 2, onBoard: true},
	{set: "edh", name: "Finale of Devastation", kind: AkCast, pips: [kop.NumManaKinds]int{kop.G: 2}, x: 1},
	{set: "edh", name: "Damnable Pact", kind: AkCast, pips: [kop.NumManaKinds]int{kop.B: 2}, x: 1},
	{set: "edh", name: "Earthquake", kind: AkCast, pips: [kop.NumManaKinds]int{kop.R: 1}, x: 1},
}

func spareTable(t *testing.T, pl sparePlay, names []string) (*kop.Table, map[string]CardID) {
	deck := []cardset.Entry{{Name: "Forest", Count: 20}}
	for _, n := range append(append([]string{pl.name}, names...), pl.others...) {
		if n != "Forest" {
			deck = append(deck, cardset.Entry{Name: n, Count: 1})
		}
	}
	tbl, _, _, err := cardsettest.Set(t, pl.set).Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for c := range tbl.Cards {
		if _, ok := id[tbl.Cards[c].Name]; !ok {
			id[tbl.Cards[c].Name] = CardID(c)
		}
	}
	return tbl, id
}

// TestPaymentsSpareLife: whatever is cast or activated, the automatic payment takes no more life than the cheapest choice of
// sources does.
func TestPaymentsSpareLife(t *testing.T) {
	r := coverRNG(7)
	paid, hurt, bad := 0, 0, 0
	for _, pl := range sparePlays {
		srcs := spareSrcs[pl.set]
		names := slices.Sorted(maps.Keys(srcs))
		tbl, id := spareTable(t, pl, names)
		for range 400 {
			var board []string
			var ss []spareSrc
			for range 2 + r.n(5) {
				n := names[r.n(len(names))]
				board, ss = append(board, n), append(ss, srcs[n])
			}
			life := 1 + r.n(8)
			cfg := PlayAllConfig()
			cfg.NoElide = true
			sc := newScenTableLib(t, tbl, id["Forest"], cfg)
			for _, n := range append(append([]string{}, board...), pl.others...) {
				sc.perm(id[n], 0)
			}
			if pl.onBoard {
				sc.perm(id[pl.name], 0)
			} else {
				sc.hand(id[pl.name], 0)
			}
			s := sc.s
			s.pl[0].life = int16(life)
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				s.perms[m.first()].flags &^= pfTapped | pfSick
			}
			a, ok := playAt(s, id[pl.name], pl.kind)
			if !ok {
				continue
			}
			var d Decision
			x := 0
			for s.Apply(a); ; s.Apply(a) {
				s.StepInto(&d)
				if d.Kind == DkPriority || d.Kind == DkNone {
					break
				}
				a = d.Options[r.n(int(d.N))]
				if d.Sub == ChX {
					x = int(a.Mode())
				}
			}
			if s.sp == 0 {
				continue // nothing on the stack: another test's business
			}
			lost := life - int(s.pl[0].life) - pl.life
			least := spareLeast(ss, pl.pips, pl.generic+x*pl.x)
			paid++
			if least > 0 {
				hurt++
			}
			if lost != least {
				if bad++; bad <= 25 {
					t.Errorf("%s, X = %d, with %v at %d life: %d life lost, %d would do", pl.name, x, board, life, lost, least)
				}
			}
		}
	}
	t.Logf("%d payments, %d that must cost life, %d wrong", paid, hurt, bad)
	if paid < 300 || hurt < 50 {
		t.Errorf("%d payments, %d that must cost life: too few", paid, hurt)
	}
}

// TestLastLifeIsSpared: at 1 life Barbarian Ring's {R} ("deals 1 damage to you") is not used while another source can pay, whatever
// kind of source that is; with nothing else it still pays (CR 601.2g, 120.3).
func TestLastLifeIsSpared(t *testing.T) {
	for _, tc := range []struct {
		name  string
		board []string
		life  int16
		want  int16
	}{
		{"nothing else", []string{"Barbarian Ring"}, 1, 0},
		{"a land", []string{"Barbarian Ring", "Mountain"}, 1, 1},
		{"a Treasure", []string{"Barbarian Ring", offerTreasure}, 1, 1},
		{"a Treasure is worth more than 1 of 5 life", []string{"Barbarian Ring", offerTreasure}, 5, 4},
		{"a granted ability", []string{"Barbarian Ring", "Path of Annihilation", "Glaring Fleshraker"}, 1, 1},
		{"a granted ability, 5 life", []string{"Barbarian Ring", "Path of Annihilation", "Glaring Fleshraker"}, 5, 5},
		{"energy", []string{"Barbarian Ring", "Solar Transformer"}, 1, 1},
		{"energy is kept while life is left", []string{"Barbarian Ring", "Solar Transformer"}, 5, 4},
		{"a filter", []string{"Barbarian Ring", "Three Tree Mascot", "Forest"}, 1, 1},
		{"a filter is not worth 1 of 5 life", []string{"Barbarian Ring", "Three Tree Mascot", "Forest"}, 5, 4},
		{"a Treasure is not worth 1 of 5 life through a filter", []string{"Barbarian Ring", "Three Tree Mascot", offerTreasure}, 5, 4},
		{"a creature that taps", []string{"Barbarian Ring", "Llanowar Elves", "Path of Annihilation", "Mountain"}, 1, 1},
	} {
		cfg := PlayAllConfig()
		if notSolver(cfg, tc.name == "a filter is not worth 1 of 5 life") { // (the solver keeps the life: one tap either way)
			continue
		}
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, tc.board, []string{"Burst Lightning"}, nil)
		s := sc.s
		s.pl[0].life, s.g.energy[0] = tc.life, 3
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		a, ok := playAt(s, id["Burst Lightning"], AkCast)
		if !ok {
			t.Errorf("%s: Burst Lightning is not offered", tc.name)
			continue
		}
		var d Decision
		for s.Apply(a); ; s.Apply(d.Options[0]) {
			if s.StepInto(&d); d.Kind == DkPriority || d.Kind == DkNone {
				break
			}
		}
		if s.pl[0].life != tc.want {
			t.Errorf("%s: %d life after paying at %d, want %d", tc.name, s.pl[0].life, tc.life, tc.want)
		}
	}
}

// TestSpareLifeMutation: without the change X spells cost life they needn't, so TestPaymentsSpareLife tests something.
func TestSpareLifeMutation(t *testing.T) {
	if DebugSolver {
		t.Skip("a switch of the old payments")
	}
	DebugWindowSpendsLife = true
	defer func() { DebugWindowSpendsLife = false }()
	pl := sparePlays[0]
	tbl, id := spareTable(t, pl, []string{"Forest", "Barbarian Ring"})
	cfg := PlayAllConfig()
	cfg.NoElide = true
	sc := newScenTableLib(t, tbl, id["Forest"], cfg)
	s := sc.s
	for _, n := range []string{"Barbarian Ring", "Forest", "Forest"} {
		s.perms[sc.slot(sc.perm(id[n], 0))].flags &^= pfTapped | pfSick
	}
	sc.hand(id[pl.name], 0)
	s.pl[0].life = 1
	a, ok := playAt(s, id[pl.name], AkCast)
	if !ok {
		t.Fatal("not offered")
	}
	s.Apply(a)
	var d Decision
	s.StepInto(&d)
	for _, o := range d.Options[:d.N] {
		if d.Sub == ChX && o.Mode() == 1 {
			s.Apply(o)
			s.StepInto(&d)
			break
		}
	}
	if s.pl[0].life > 0 {
		t.Errorf("%d life left: battlefield order spares it already", s.pl[0].life)
	}
}

// TestLastLifeBesideOtherCosts: what the play itself takes counts: life it pays later (CR 601.2h), and a sacrifice it still owes.
func TestLastLifeBesideOtherCosts(t *testing.T) {
	for _, tc := range []struct {
		name, card string
		board      []string
		x          uint8
		life, want int16
	}{
		{"the ability costs 2 life", "Lunar Convocation", []string{"Swamp", "Cephalid Coliseum", offerTreasure}, 0, 3, 1},
		{"the ability costs 2 life, nothing else pays", "Lunar Convocation", []string{"Swamp", "Cephalid Coliseum"}, 0, 3, 0},
		{"X beside a filter", "Wildwood Scourge", []string{"Forest", "Three Tree Mascot", "Barbarian Ring", "Mountain"}, 1, 1, 1},
		{"X with a source too few beside a filter", "Wildwood Scourge", []string{"Forest", "Three Tree Mascot", "Barbarian Ring"}, 1, 2, 1},
		{"X, a Treasure is worth more than 1 of 4 life", "Goblin Negotiation", []string{"Vampire Nighthawk", "Barbarian Ring", "Swamp", "Cephalid Coliseum", "Three Tree Mascot", offerTreasure}, 1, 4, 2},
		{"X is life", "Toxic Deluge", []string{offerSpawn, offerSpawn, "Barbarian Ring", "Swamp"}, 3, 4, 1},
		{"X is life, two painful lands", "Toxic Deluge", []string{offerSpawn, "Cephalid Coliseum", "Barbarian Ring", offerSpawn, offerTreasure}, 3, 4, 1},
		{"the only sacrifice stays", "Eviscerator's Insight", []string{"Swamp", "Barbarian Ring", "Three Tree Mascot", offerTreasure}, 0, 5, 4},
	} {
		cfg := PlayAllConfig()
		cfg.NoElide = true
		board, hand, kind := tc.board, []string{tc.card}, AkCast
		if tc.card == "Lunar Convocation" {
			board, hand, kind = append(append([]string{}, board...), tc.card), nil, AkActivate
		}
		sc, id := offerScen(t, cfg, board, hand, nil)
		s := sc.s
		s.pl[0].life = tc.life
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		a, ok := playAt(s, id[tc.card], kind)
		if !ok {
			t.Errorf("%s: not offered", tc.name)
			continue
		}
		var d Decision
		for s.Apply(a); ; s.Apply(a) {
			if s.StepInto(&d); d.Kind == DkPriority || d.Kind == DkNone {
				break
			}
			a = d.Options[0]
			for _, o := range d.Options[:d.N] {
				if d.Sub == ChX && o.Mode() == tc.x {
					a = o
				}
			}
		}
		if s.pl[0].life != tc.want || s.sp != 1 {
			t.Errorf("%s: %d life after paying at %d, want %d; %d on the stack", tc.name, s.pl[0].life, tc.life, tc.want, s.sp)
		}
	}
}

// TestUnpayableXNotOffered: X = 3 can't be paid with {B}{B} by these four sources. It was offered because trying it ended the game: the
// Coliseums' damage killed the player before the cast was complete (CR 601.2h, 704.5a). X = 1 leaves 1 life.
func TestUnpayableXNotOffered(t *testing.T) {
	cfg := PlayAllConfig()
	cfg.NoElide = true
	sc, id := offerScen(t, cfg, []string{"K'rrik, Son of Yawgmoth", "Serra Angel", "Cephalid Coliseum", offerTreasure, offerTreasure, "Cephalid Coliseum"}, []string{"Exsanguinate"}, nil)
	s := sc.s
	s.pl[0].life = 2
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		s.perms[m.first()].flags &^= pfTapped | pfSick
	}
	a, ok := playAt(s, id["Exsanguinate"], AkCast)
	if !ok {
		t.Fatal("not offered")
	}
	s.Apply(a)
	var d Decision
	s.StepInto(&d)
	if d.Sub != ChX {
		t.Fatalf("X is not asked: %v", d.Sub)
	}
	for _, o := range d.Options[:d.N] {
		if o.Mode() > 2 {
			t.Errorf("X = %d is offered", o.Mode())
		}
	}
}

// TestNoLifeAlwaysPayable: Toxic Deluge for X = 0 is cast even if the two painful lands it takes leave its player at -1 life (CR 119.4b); it
// was taken back, and so was the X = 1 offered beside it, which can't be paid (CR 119.4).
func TestNoLifeAlwaysPayable(t *testing.T) {
	for _, tc := range []struct {
		life int16
		xs   int
		left int16 // after X = 0
	}{{1, 1, -1}, {2, 1, 0}, {3, 2, 1}} {
		if DebugSolver && tc.life == 3 {
			tc.xs = 1 // X = 1 costs the last life and X = 0 doesn't
		}
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, id := offerScen(t, cfg, []string{"Barbarian Ring", "Barbarian Ring", "Swamp"}, []string{"Toxic Deluge"}, nil)
		s := sc.s
		s.pl[0].life = tc.life
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		a, ok := playAt(s, id["Toxic Deluge"], AkCast)
		if !ok {
			t.Fatalf("at %d life: not offered", tc.life)
		}
		s.Apply(a)
		var d Decision
		s.StepInto(&d)
		if d.Sub != ChX || int(d.N) != tc.xs {
			t.Fatalf("at %d life: %d values of X offered, want %d", tc.life, d.N, tc.xs)
		}
		undos := s.undos
		s.Apply(d.Options[0])
		s.StepInto(&d)
		if s.undos != undos || s.sp != 1 || s.pl[0].life != tc.left {
			t.Errorf("at %d life, X = 0: %d life left, %d on the stack, taken back %d times", tc.life, s.pl[0].life, s.sp, s.undos-undos)
		}
	}
}
