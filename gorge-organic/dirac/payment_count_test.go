package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// countPays reports whether some choice of sources, and of 2 life for {B}
// beside K'rrik, pays g generic, b {B}, u {U} and l life from life in all. It
// is written from the rules (CR 107.4f, 119.4, 601.2g-h), without the engine's
// own census: damage first, at any life total (CR 120.3, 704.5a), then the life.
func countPays(board []string, life, g, b, u, l int, krrik bool) bool {
	type src struct {
		b, u bool
		pain int
	}
	kinds := map[string]src{
		"Swamp": {b: true}, "Island": {u: true}, "Forest": {}, offerTreasure: {b: true, u: true},
		"Barbarian Ring": {pain: 1}, "Cephalid Coliseum": {u: true, pain: 1},
	}
	var ss []src
	for _, n := range board {
		if x, ok := kinds[n]; ok {
			ss = append(ss, x)
		}
	}
	for m := range 1 << len(ss) {
		n, pain, bs, us, both := 0, 0, 0, 0, 0
		for i, x := range ss {
			if m>>i&1 == 0 {
				continue
			}
			n++
			pain += x.pain
			switch {
			case x.b && x.u:
				both++
			case x.b:
				bs++
			case x.u:
				us++
			}
		}
		for f := 0; f <= b && (krrik || f == 0); f++ {
			owed := l + 2*f
			if n == g+b-f+u && max(b-f-bs, 0)+max(u-us, 0) <= both && (owed == 0 || pain+owed <= life) {
				return true
			}
		}
	}
	return false
}

// TestOfferedPlaysArePayable: on random boards a play is on the menu exactly
// when it can be paid for.
func TestOfferedPlaysArePayable(t *testing.T) {
	srcs := []string{"Barbarian Ring", "Cephalid Coliseum", "Swamp", "Forest", "Island", offerTreasure}
	r := coverRNG(99)
	yes, no := 0, 0
	for _, x := range []struct {
		name       string
		g, b, u, l int
		zone       byte
	}{
		{"Vampire Nighthawk", 1, 2, 0, 0, 'h'},
		{"Phyrexian Arena", 1, 2, 0, 0, 'h'},
		{"Toxic Deluge", 2, 1, 0, 0, 'h'},
		{"Lunar Convocation", 1, 1, 0, 2, 'b'}, // {1}{B}, Pay 2 life: Draw a card
		{"Deep Analysis", 1, 0, 1, 3, 'g'},     // flashback {1}{U}, Pay 3 life
	} {
		for range 200 {
			var board, hand, grave []string
			krrik := r.n(3) != 0
			if krrik {
				board = append(board, "K'rrik, Son of Yawgmoth")
			}
			for range 1 + r.n(4) {
				board = append(board, srcs[r.n(len(srcs))])
			}
			life := 1 + r.n(7)
			want := countPays(board, life, x.g, x.b, x.u, x.l, krrik)
			all := board
			switch x.zone {
			case 'h':
				hand = []string{x.name}
			case 'g':
				grave = []string{x.name}
			default:
				all = append(all[:len(all):len(all)], x.name)
			}
			sc, id := offerScen(t, PlayAllConfig(), all, hand, grave)
			sc.s.pl[0].life = int16(life)
			kind := AkCast
			if x.zone == 'b' {
				kind = AkActivate
			}
			if _, got := playAt(sc.s, id[x.name], kind); got != want {
				t.Errorf("%s with %v at %d life: offered %v, can be paid %v", x.name, board, life, got, want)
			}
			if want {
				yes++
			} else {
				no++
			}
		}
	}
	if yes < 100 || no < 100 {
		t.Errorf("%d payable boards and %d others: too few of one kind", yes, no)
	}
}

// TestLifeBesideDamageAndAGrant: Path of Annihilation grants Eldrazi a mana
// ability. Beside it Deep Analysis's flashback ({1}{U}, Pay 3 life) was offered
// at 3 life with Cephalid Coliseum the only {U}, and left the player at -1 (CR
// 119.4). Two such lands can still be offered; the cast is then reversed.
func TestLifeBesideDamageAndAGrant(t *testing.T) {
	for _, tc := range []struct {
		lands []string
		life  int16
		want  bool
	}{
		{[]string{"Cephalid Coliseum", "Swamp"}, 3, false},
		{[]string{"Cephalid Coliseum", "Swamp"}, 4, true},
		{[]string{"Island", "Swamp"}, 3, true},
	} {
		sc, id := offerScen(t, PlayAllConfig(), append([]string{"Path of Annihilation"}, tc.lands...), nil, []string{"Deep Analysis"})
		sc.s.pl[0].life = tc.life
		if _, got := playAt(sc.s, id["Deep Analysis"], AkCast); got != tc.want {
			t.Errorf("%v at %d life: offered %v, want %v", tc.lands, tc.life, got, tc.want)
		}
	}
	cfg := PlayAllConfig()
	cfg.NoElide = true
	sc, id := offerScen(t, cfg, []string{"Path of Annihilation", "Cephalid Coliseum", "Cephalid Coliseum"}, nil, []string{"Deep Analysis"})
	sc.s.pl[0].life = 4 // 2 damage and 3 life
	if a, ok := playAt(sc.s, id["Deep Analysis"], AkCast); ok {
		var d Decision
		for sc.s.Apply(a); ; sc.s.Apply(d.Options[0]) {
			if sc.s.StepInto(&d); d.Kind == DkPriority || d.Kind == DkNone {
				break
			}
		}
		if sc.s.pl[0].life < 0 || sc.s.sp != 0 {
			t.Errorf("%d life left, %d spells on the stack", sc.s.pl[0].life, sc.s.sp)
		}
	}
}

// TestTurnUpLifeBesideDamage: a manifested Vampire Nighthawk ({1}{B}{B})
// beside K'rrik is turned face up exactly when its cost can be paid, and every
// answer its pips offer completes (CR 107.4f, 116.2b, 119.4).
func TestTurnUpLifeBesideDamage(t *testing.T) {
	for _, lands := range [][]string{{"Barbarian Ring"}, {"Barbarian Ring", "Swamp"}, {"Barbarian Ring", "Forest"}, {"Swamp", offerTreasure, "Barbarian Ring"}} {
		for life := 1; life <= 6; life++ {
			cfg := PlayAllConfig()
			cfg.NoElide = true
			sc, _ := offerScen(t, cfg, append([]string{"Guardian of the Forgotten", "K'rrik, Son of Yawgmoth"}, lands...), []string{"Vampire Nighthawk"}, nil)
			s := sc.s
			s.pl[0].life = int16(life)
			o := s.pl[0].hand[0]
			s.detach(o)
			sl := s.enterFaceDown(sc.k, o, 0, 1)
			s.markFaceDown(sl, false)
			var d, f Decision
			s.StepInto(&d)
			offered := false
			w, r := new(State), coverRNG(5)
			for _, a := range d.Options[:d.N] {
				if a.Kind() != AkTurnFaceUp {
					continue
				}
				offered = true
				for range 40 {
					w.CopyFrom(s)
					for w.Apply(a); ; w.Apply(f.Options[r.n(int(f.N))]) {
						if w.StepInto(&f); f.Kind != DkChoose || f.Sub != ChGenPip {
							break
						}
					}
					if w.faceDown(w.k(), sl) || w.pl[0].life < 0 {
						t.Fatalf("%v at %d life: the pips are answered and the card is face down %v at %d life", lands, life, w.faceDown(w.k(), sl), w.pl[0].life)
					}
				}
			}
			if want := countPays(lands, life, 1, 2, 0, 0, true); offered != want {
				t.Errorf("%v at %d life: offered %v, can be paid %v", lands, life, offered, want)
			}
		}
	}
}

// TestTurnUpBesideAFilter: a land that deals damage beside a "{1}: Add one
// mana of any color" source. The menu's relaxed walk counts mana no plan taps,
// and working out the turn-up used to panic ("autopay found no plan"). Where
// the turn-up is offered, every answer completes it.
func TestTurnUpBesideAFilter(t *testing.T) {
	for _, tc := range []struct {
		lands []string
		life  int16
		want  bool
	}{
		{[]string{"Cephalid Coliseum", "Hidden Grotto"}, 7, true},
		{[]string{"Barbarian Ring", "Three Tree Mascot", "Forest", "Forest"}, 20, true},
		{[]string{"Barbarian Ring", "Hidden Grotto", "Forest"}, 5, true},
		{[]string{"Barbarian Ring", "Hidden Grotto"}, 2, false}, // {1}{B}, 2 life and 1 damage
	} {
		cfg := PlayAllConfig()
		cfg.NoElide = true
		sc, _ := offerScen(t, cfg, append([]string{"Guardian of the Forgotten", "K'rrik, Son of Yawgmoth"}, tc.lands...), []string{"Vampire Nighthawk"}, nil)
		s := sc.s
		s.pl[0].life = tc.life
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			s.perms[m.first()].flags &^= pfTapped | pfSick
		}
		o := s.pl[0].hand[0]
		s.detach(o)
		sl := s.enterFaceDown(sc.k, o, 0, 1)
		s.markFaceDown(sl, false)
		var d, f Decision
		s.StepInto(&d)
		offered := false
		w, r := new(State), coverRNG(5)
		for _, a := range d.Options[:d.N] {
			if a.Kind() != AkTurnFaceUp {
				continue
			}
			offered = true
			for range 40 {
				w.CopyFrom(s)
				for w.Apply(a); ; w.Apply(f.Options[r.n(int(f.N))]) {
					if w.StepInto(&f); f.Kind != DkChoose {
						break
					}
				}
				if w.faceDown(w.k(), sl) || w.pl[0].life < 0 {
					t.Fatalf("%v at %d life: the pips are answered and the card is face down %v at %d life", tc.lands, tc.life, w.faceDown(w.k(), sl), w.pl[0].life)
				}
			}
		}
		if offered != tc.want {
			t.Errorf("%v at %d life: offered %v, want %v", tc.lands, tc.life, offered, tc.want)
		}
	}
}

// TestCycleXPaysOnlyWhatThereIs: Decree of Justice, "When you cycle this card,
// you may pay {X}": with {W}{C}{C} floating for the cycling, a Forest and Solar
// Transformer pay 2 at most (CR 118.3). X = 3 was offered, tapped both and
// made nothing.
func TestCycleXPaysOnlyWhatThereIs(t *testing.T) {
	cfg := PlayConfig()
	cfg.NoElide = true
	sc, id := offerScen(t, cfg, []string{"Forest", "Solar Transformer"}, []string{"Decree of Justice"}, nil)
	s := sc.s
	s.g.energy[0] = 2
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		s.perms[m.first()].flags &^= pfTapped | pfSick
	}
	s.pl[0].pool = [6]uint8{kop.W: 1, kop.C: 2}
	a, ok := playAt(s, id["Decree of Justice"], AkActivate)
	if !ok {
		t.Fatal("Decree of Justice can't be cycled")
	}
	var d Decision
	for s.Apply(a); ; s.Apply(MakeAction(AkPass, 0, 0, 0)) {
		if s.StepInto(&d); d.Kind == DkChoose {
			break
		}
	}
	for x := 1; x <= 4; x++ {
		w := new(State)
		w.CopyFrom(s)
		w.Apply(d.Options[x])
		var e Decision
		if w.StepInto(&e); (e.N == 2) != (x <= 2) {
			t.Errorf("X = %d: %d answers", x, e.N)
		}
	}
}

// TestExtortIsPaidOnceChosen: extort's {W/B} may come from any mana ability
// (CR 605.3a): Solar Transformer's "{T}, Pay {E}: Add one mana of any color".
// Paying drains, and what can't pay isn't offered or tapped.
func TestExtortIsPaidOnceChosen(t *testing.T) {
	for _, tc := range []struct {
		source string
		energy uint8
		want   bool
	}{{"Solar Transformer", 1, true}, {"Solar Transformer", 0, false}, {"Swamp", 0, true}, {"Forest", 0, false}} {
		for name, cfg := range map[string]Config{"play": PlayConfig(), "every play": PlayAllConfig()} {
			sc, id := offerScen(t, cfg, []string{"Sorin of House Markov", "Mountain", tc.source}, []string{"Burst Lightning"}, nil)
			s := sc.s
			s.g.energy[0] = tc.energy
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				s.perms[m.first()].flags &^= pfTapped | pfSick
			}
			a, ok := playAt(s, id["Burst Lightning"], AkCast)
			if !ok {
				t.Fatal("Burst Lightning is not offered")
			}
			var d Decision
			paid := false
			for s.Apply(a); ; s.Apply(a) {
				if s.StepInto(&d); d.Kind == DkNone || (d.Kind == DkPriority || d.Kind == DkAttackers) && s.sp == 0 {
					break
				}
				a = d.Options[0]
				if d.Kind == DkPriority {
					a = MakeAction(AkPass, 0, 0, 0)
				} else if d.Sub == ChGenPay {
					for _, o := range d.Options[:d.N] {
						if o.Mode() == 1 {
							a, paid = o, true
						}
					}
				}
			}
			tapped := sc.s.perms[sc.slot(sc.untappedOrTapped(id[tc.source]))].flags&pfTapped != 0
			if gain := s.pl[0].life == 21 && s.pl[1].life == 19; paid != tc.want || tapped != tc.want || gain != tc.want {
				t.Errorf("%s, %s with %d energy: paid %v, source tapped %v, life %d v %d; want %v", name, tc.source, tc.energy, paid, tapped, s.pl[0].life, s.pl[1].life, tc.want)
			}
		}
	}
}

// untappedOrTapped is seat 0's permanent of card c.
func (sc *scen) untappedOrTapped(c CardID) Obj {
	for m := sc.s.ctrlM[0]; m.any(); m = m.rest() {
		if sc.s.cardAt(m.first()) == c {
			return sc.s.perms[m.first()].obj
		}
	}
	return NoObj
}
