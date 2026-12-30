package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestReducerPaysForItsOwnSpell: a creature that makes a spell cheaper can be sacrificed to Phyrexian Tower to pay for it. The total
// cost is worked out before mana abilities are activated (CR 601.2f-g), so the spell stays cheaper: also where the reduction came
// off {X}, or let life pay a coloured pip.
func TestReducerPaysForItsOwnSpell(t *testing.T) {
	defer func(was bool) { DebugSolver = was }(DebugSolver)
	DebugSolver = true
	const tower, wastes, command = "Phyrexian Tower", "Snow-Covered Wastes", "Kozilek's Command"
	for _, tc := range []struct {
		card  string
		board []string
		none  uint8 // {C} floating
		x     uint8 // the largest X
		life  int   // the most life paid
	}{
		{command, []string{tower, "Ral, Monsoon Mage"}, 3, 4, 0}, // {X}{C}{C} for {1} less
		{command, []string{tower, wastes, "Ral, Monsoon Mage"}, 3, 5, 0},
		{command, []string{tower, "It That Heralds the End", wastes, wastes, wastes, wastes, wastes, wastes}, 0, 7, 0}, // for {1} less from X = 5 on
		{"Necrodominance", []string{tower, "K'rrik, Son of Yawgmoth"}, 0, 0, 6},                                        // {2}{B}{B}{B}, each {B} 2 life
	} {
		sc, id := offerScen(t, PlayAllConfig(), tc.board, []string{tc.card}, nil)
		s := sc.s
		readySources(s)
		s.pl[0].pool[kop.C] = tc.none
		s.BotMenu()
		a, ok := playAt(s, id[tc.card], AkCast)
		if !ok {
			t.Errorf("%s, %v: not offered", tc.card, tc.board)
			continue
		}
		most, gone, paid := uint8(0), 0, 0
		for i := range uint64(300) {
			r := coverRNG(i + 1)
			w := stEnd(s, a, r.n)
			if w.undos != s.undos || w.sp <= s.sp {
				t.Errorf("%s, %v: taken back", tc.card, tc.board)
				break
			}
			most = max(most, uint8(w.stack[w.sp-1].x))
			paid = max(paid, int(s.pl[0].life)-int(w.pl[0].life))
			if w.ctrlM[0].count() < s.ctrlM[0].count() {
				gone++
			}
		}
		if most != tc.x || paid != tc.life || gone == 0 {
			t.Errorf("%s, %v: X up to %d, want %d; %d life paid, want %d; the creature sacrificed in %d of 300 tries", tc.card, tc.board, most, tc.x, paid, tc.life, gone)
		}
	}
}
