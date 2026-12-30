package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestFeeSacrifice: a mana ability that sacrifices another permanent pays a ward or an "unless you pay" cost in both of dirac's ways to
// pay one, the window's walk and Config.PlanFees; only when nothing else does; and the payer chooses the permanent.
func TestFeeSacrifice(t *testing.T) {
	const tower, bears, giant, elves, altar, bat = "Phyrexian Tower", "Healer's Hawk", "Vampire Nighthawk", "Llanowar Elves", "Ashnod's Altar", "Syr Konrad, the Grim"
	for _, c := range []struct {
		name  string
		board []string
		fee   uint8
		pays  bool
		dies  int // how many permanents are sacrificed
		asks  int // how many the payer chooses among
	}{
		{"the only creature", []string{tower, bears}, 2, true, 1, 0},
		{"a choice of two", []string{tower, bears, giant}, 2, true, 1, 2},
		{"no creature", []string{tower}, 2, false, 0, 0},
		{"one creature is too few", []string{tower, bears}, 3, false, 0, 0},
		{"a land beside it", []string{tower, bears, "Plains"}, 3, true, 1, 0},
		{"lands pay it", []string{tower, bears, "Plains"}, 2, true, 0, 0},
		{"a mana creature taps first", []string{tower, elves}, 3, true, 1, 0},
		{"an altar", []string{altar, elves}, 3, true, 1, 0},
		{"an altar's choice of two", []string{altar, "Insidious Fungus", bat}, 2, true, 1, 2},
	} {
		for _, plan := range []bool{false, true} {
			for _, mode := range []uint8{winPay, winWard} {
				set := "fdnblbmh3"
				if c.board[0] == altar {
					set = "hosted-cmdr"
				}
				sc, os := feeBoard(t, set, plan, c.board)
				fee := kop.ManaCost{Generic: c.fee}
				sc.s.g.pickF = pfModes
				if mode == winWard {
					sc.s.g.pickF = pfWard
				}
				offered, _ := sc.s.windowPays(sc.k, 0, kop.PayMana, sc.s.g.pickF, int(c.fee), 0)
				if offered = offered || sc.s.canPayGenFor(sc.k, 0, kop.PayMana, sc.s.g.pickF, int(c.fee), 0, 0); offered != c.pays {
					t.Errorf("%s, plan %v, window %d: offered %v, want %v", c.name, plan, mode, offered, c.pays)
				}
				if !c.pays {
					continue
				}
				paused, short := sc.s.payWindowAsk(sc.k, 0, &fee, mode)
				if paused != (c.asks > 0) || short {
					t.Fatalf("%s, plan %v, window %d: asks %v short %v", c.name, plan, mode, paused, short)
				}
				if paused {
					var d Decision
					if !sc.s.askOptionsWinTap(sc.k, &d) || d.Sub != ChCostSacrifice || int(d.N) != c.asks {
						t.Fatalf("%s, plan %v, window %d: the ask is %v with %d options, want %d", c.name, plan, mode, d.Sub, d.N, c.asks)
					}
					_, cand, _ := sc.s.winTapPick(sc.k, d.Options[1])
					picked := sc.s.perms[cand].obj
					sc.s.res.ask = raNone
					sc.s.tapXDo(sc.k, 0, tapXStep{sl: sc.s.g.winSrc, cand: cand, cand2: NoSlot})
					if paused, short = sc.s.payWindow(sc.k, 0, &fee, mode == winPay); paused || short || sc.s.objs[picked].zone == kop.ZoneBattlefield {
						t.Fatalf("%s, plan %v, window %d: after the choice: paused %v short %v", c.name, plan, mode, paused, short)
					}
				}
				gone := 0
				for _, o := range os {
					if sc.s.objs[o].zone != kop.ZoneBattlefield {
						gone++
					}
				}
				if gone != c.dies || sc.s.pl[0].pool != ([kop.NumManaKinds]uint8{}) {
					t.Errorf("%s, plan %v, window %d: %d sacrificed, want %d; pool %v", c.name, plan, mode, gone, c.dies, sc.s.pl[0].pool)
				}
			}
		}
	}
}
