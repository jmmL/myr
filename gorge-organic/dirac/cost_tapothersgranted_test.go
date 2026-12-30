package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestTapOthersKeptFromGrantedMana: Eladamri, Korvecdal's "{G}, {T}, Tap two
// untapped creatures you control" beside three Eldrazi that two copies of Path
// of Annihilation let make any color. One Eldrazi makes the {G} and the other
// two pay the tap cost (CR 601.2g-h). The prefix search used to tap two of
// them for mana, because a board equal to one already seen was priced from the
// floating mana alone, and the tap cost then had one creature left to choose
// for two picks: a decision with no options.
func TestTapOthersKeptFromGrantedMana(t *testing.T) {
	const eladamri = "Eladamri, Korvecdal"
	eldrazi := []string{"Snapping Voidcraw", "Titans' Vanguard", "Boggart Trawler"}
	for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
		for paths := 1; paths <= 3; paths++ {
			cfg.NoElide = true
			board := []string{"Swamp", "Swamp", "Swamp"}
			for i := 0; i < paths; i++ {
				board = append(board, "Path of Annihilation")
			}
			board = append(append(board, eladamri), eldrazi...)
			sc, id := offerScen(t, cfg, board, []string{"Boggart Trawler"}, nil)
			s := sc.s
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				s.perms[m.first()].flags &^= pfTapped | pfSick
			}
			var d Decision
			a, ok := offeredAction(s, &d, func(a Action) bool {
				return a.Kind() == AkActivate && s.objs[Obj(a.Source())].card == id[eladamri]
			})
			if !ok {
				t.Fatalf("offer all %v, %d Paths: the ability is not offered", s.offerAll(0), paths)
			}
			s.Apply(a)
			sc.settle(t)
			tapped := 0
			for _, name := range eldrazi {
				if n := sc.tappedOf(id[name]); n > 0 {
					tapped += n
				}
			}
			if s.sp == 0 || tapped != 3 {
				t.Errorf("offer all %v, %d Paths: stack %d, %d Eldrazi tapped, want the ability on the stack and all three tapped",
					s.offerAll(0), paths, s.sp, tapped)
			}
		}
	}
}

// tappedOf counts seat 0's tapped permanents of card c.
func (sc *scen) tappedOf(c kop.CardID) (n int) {
	for m := sc.s.ctrlM[0]; m.any(); m = m.rest() {
		if sl := m.first(); sc.s.cardAt(sl) == c && sc.s.perms[sl].flags&pfTapped != 0 {
			n++
		}
	}
	return n
}
