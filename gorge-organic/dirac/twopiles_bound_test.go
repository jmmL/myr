package dirac

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestTwoPilesWideReveal: a reveal of twelve is split by the opponent under
// kop.TpOppSeparates, and so is one of forty (Epiphany at the Drownyard's X
// plus one); every revealed card is offered, and the pile in the hand and the
// one in the graveyard are the split's.
func TestTwoPilesWideReveal(t *testing.T) {
	run := func(t *testing.T, n int) (sc *scen, split bool, by uint8) {
		t.Helper()
		tbl, ids := kcapsTable(t, kop.CardDef{Name: "Test Piles", Types: kop.TSorcery,
			Abilities: []kop.Ability{{Kind: kop.AbSpell, Prog: []kop.Instr{
				{Op: kop.OpPeek, Obj: kop.RefController, A: kop.Const(n), C: int16(kop.PeekPublic | kop.PeekRemember)},
				{Op: kop.OpTwoPiles, Obj: kop.RefController, B: kop.Const(kop.TpOppSeparates), C: int16(kop.ZoneHand)},
			}}}})
		tbl.Exprs = []kop.Expr{} // non-nil: the generated interpreter
		sc, _ = wideLibScen(t, tbl, n+5)
		c := sc.hand(ids[0], 0)
		sc.stepTo(t, 40, func() bool { return split || sc.s.Stalled() }, func(d *Decision) (Action, bool) {
			if d.Kind == DkChoose && d.Sub == ChGenPileSplit {
				split, by = true, d.Player
				if got := int(sc.s.g.nrem); got != n {
					t.Fatalf("%d remembered at the split, want %d", got, n)
				}
				return MakeAction(AkChoose, TCode(sc.s.g.rem[0]), 0, 0), true
			}
			for i := 0; i < int(d.N); i++ {
				if a := d.Options[i]; a.Kind() == AkCast && a.Source() == TCode(uint8(c)) {
					return a, true
				}
			}
			for i := 0; i < int(d.N); i++ {
				if d.Options[i].Kind() == AkPass {
					return d.Options[i], true
				}
			}
			return 0, false
		})
		return sc, split, by
	}
	sc, split, by := run(t, 12)
	if !split || sc.s.Stalled() {
		t.Fatalf("12 revealed: split asked %v, stalled %v (%s)", split, sc.s.Stalled(), StallName(sc.s.StallReason()))
	}
	if by != 1 {
		t.Fatalf("12 revealed: the split asked p%d, want the opponent p1", by)
	}
	const n = 40
	sc, split, _ = run(t, n)
	if !split || sc.s.Stalled() {
		t.Fatalf("%d revealed: split asked %v, stalled %v (%s)", n, split, sc.s.Stalled(), StallName(sc.s.StallReason()))
	}
	s, k := sc.s, sc.k
	pile, rest := []Obj{s.g.rem[0]}, []Obj(nil) // run picked the first card
	for i := n - 1; i > 0; i-- {                // pile A: every third card, the deepest first
		if i%3 == 0 {
			pile = append(pile, s.g.rem[i])
		}
	}
	for i, o := range s.g.rem[:n] {
		if i%3 != 0 {
			rest = append(rest, o)
		}
	}
	for i, o := range pile[1:] {
		var d Decision
		s.resolveOptions(k, &d)
		if int(d.N) != n-i {
			t.Fatalf("pick %d: %d options, want %d and Done", i+1, d.N, n-i-1)
		}
		s.applyResolve(k, MakeAction(AkChoose, TCode(o), 0, 0))
	}
	hand0 := int(s.pl[0].handN)
	s.applyResolve(k, MakeAction(AkDone, 0, 0, 0))
	s.applyResolve(k, MakeAction(AkChoose, 0, 0, 0)) // pile A to the hand
	if got := s.pl[0].hand[hand0:s.pl[0].handN]; !slices.Equal(got, pile) {
		t.Fatalf("hand %v, want pile A %v", got, pile)
	}
	if got := s.pl[0].grave[:min(int(s.pl[0].graveN), len(rest))]; !slices.Equal(got, rest) || s.Stalled() {
		t.Fatalf("graveyard %v, want pile B %v (stall %q)", got, rest, StallName(s.StallReason()))
	}
}
