package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestImproviseKeepsTreasure: Kappa Cannoneer's ({5}{U}, improvise) mana beside a Treasure that entered before six Islands.
// With no artifact tapped for it the Islands pay the whole cost (CR 601.2g, 702.126a), so the automatic payment on the
// play surfaces sacrifices nothing. With only five lands the Treasure still pays.
func TestImproviseKeepsTreasure(t *testing.T) {
	const kc = "Kappa Cannoneer"
	for _, tc := range []struct {
		lands int
		kept  bool
	}{{6, true}, {5, false}} {
		for _, cfg := range []Config{PlayAllConfig(), PlayConfig()} {
			board := []string{offerTreasure}
			for range tc.lands {
				board = append(board, "Island")
			}
			cfg.NoElide = true
			sc, id := offerScen(t, cfg, board, []string{kc}, nil)
			s := sc.s
			var d Decision
			a, ok := offeredAction(s, &d, func(a Action) bool {
				return a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id[kc]
			})
			if !ok {
				t.Fatalf("%d lands: not offered", tc.lands)
			}
			o := Obj(a.Source())
			undos := s.undos
			s.Apply(a)
			s.StepInto(&d)
			if d.Sub != ChGenConvoke || d.Options[0].Kind() != AkDone {
				t.Fatalf("%d lands: no improvise question with done first", tc.lands)
			}
			s.Apply(d.Options[0])
			s.StepInto(&d)
			if s.undos != undos || s.objs[o].zone != kop.ZoneStack {
				t.Fatalf("%d lands: the cast didn't complete", tc.lands)
			}
			if kept := len(gone(sc, board, id)) == 0; kept != tc.kept {
				t.Errorf("%d lands: Treasure kept = %v, want %v", tc.lands, kept, tc.kept)
			}
		}
	}
}
