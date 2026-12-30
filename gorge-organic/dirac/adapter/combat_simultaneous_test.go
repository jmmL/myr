package adapter

import (
	"fmt"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
)

// TestSimultaneousOutOfOrderCombatSubmit confirms that dirac/adapter accepts
// simultaneous attacker and blocker declarations in ANY click order (e.g.
// highest-slot creature before lowest-slot creature), even though the low-level
// dirac.State API steps one pick at a time in slot order.
func TestSimultaneousOutOfOrderCombatSubmit(t *testing.T) {
	a := map[string]int{"Llanowar Elves": 16, "Forest": 24}
	b := map[string]int{"Llanowar Elves": 16, "Forest": 24}
	testedAtk := false
	testedBlk := false
	mh3LabelGames(t, a, b, func(g *Game) bool {
		d := g.Pending()
		if d.Kind == decision.KAttackers && !testedAtk && len(d.Options) >= 2 {
			fg := g.Fork().(*Game)
			hi := len(d.Options) - 1
			lo := 0
			if err := fg.Submit(decision.Intent{Seq: d.Seq, Player: d.Player, Choices: []int{hi, lo}}); err != nil {
				t.Fatalf("out-of-order attacker submit [%d,%d] failed: %v", hi, lo, err)
			}
			testedAtk = true
			return testedAtk && testedBlk
		}
		if d.Kind == decision.KBlockers && !testedBlk && len(d.Options) >= 2 {
			first := -1
			second := -1
			for i := len(d.Options) - 1; i >= 0; i-- {
				if first < 0 {
					first = i
				} else if d.Options[i].Obj != d.Options[first].Obj {
					second = i
					break
				}
			}
			if first >= 0 && second >= 0 {
				fg := g.Fork().(*Game)
				if err := fg.Submit(decision.Intent{Seq: d.Seq, Player: d.Player, Choices: []int{first, second}}); err != nil {
					t.Fatalf("out-of-order blocker submit [%d,%d] failed: %v", first, second, err)
				}
				testedBlk = true
				return testedAtk && testedBlk
			}
		}
		return false
	})
	if !testedAtk || !testedBlk {
		t.Fatalf("testedAtk=%v testedBlk=%v, want both true", testedAtk, testedBlk)
	}
}

// TestTrampleDivisionAdapterLabels checks that a trample attacker blocked by
// 2+ creatures exposes division options whose first option names the defending
// player/target spillover and whose over-assign options omit it.
func TestTrampleDivisionAdapterLabels(t *testing.T) {
	a := map[string]int{"Quilled Greatwurm": 8, "Forest": 32}
	b := map[string]int{"Llanowar Elves": 16, "Forest": 24}
	mh3LabelGames(t, a, b, func(g *Game) bool {
		d := g.Pending()
		if d.Kind != decision.KBlockers || len(d.Options) < 2 {
			return false
		}
		byTarget := map[int][]int{}
		for i, o := range d.Options {
			byTarget[int(o.Attacker)] = append(byTarget[int(o.Attacker)], i)
		}
		for _, idxs := range byTarget {
			if len(idxs) < 2 {
				continue
			}
			seen := map[int]bool{}
			var picks []int
			for _, idx := range idxs {
				if !seen[int(d.Options[idx].Obj)] {
					seen[int(d.Options[idx].Obj)] = true
					picks = append(picks, idx)
					if len(picks) == 2 {
						break
					}
				}
			}
			if len(picks) != 2 {
				continue
			}
			fg := g.Fork().(*Game)
			if err := fg.Submit(decision.Intent{Seq: d.Seq, Player: d.Player, Choices: picks}); err != nil {
				continue
			}
			// Advance past blocker priority to combat damage division.
			for step := 0; step < 10 && fg.Pending() != nil; step++ {
				fd := fg.Pending()
				if fd.Kind == decision.KChoose && len(fd.Options) > 0 && fd.Options[0].Kind == "division" {
					if fg.cardName(fg.RefOf(fd.Source)) != "Quilled Greatwurm" {
						return false
					}
					parts0 := strings.Split(fd.Options[0].Label, ",")
					if len(parts0) < 3 {
						t.Fatalf("trample opt 0 label %q missing defender spillover", fd.Options[0].Label)
					}
					checkDamageDivision(t, fg, fd)
					lastLabel := fd.Options[len(fd.Options)-1].Label
					partsLast := strings.Split(lastLabel, ",")
					if len(partsLast) != len(parts0)-1 {
						t.Fatalf("trample over-assign label %q should have %d parts (no defender damage), got %d", lastLabel, len(parts0)-1, len(partsLast))
					}
					return true
				}
				if fd.Kind != decision.KPriority {
					break
				}
				passIdx := -1
				for i, o := range fd.Options {
					if o.Kind == "pass" {
						passIdx = i
						break
					}
				}
				if passIdx < 0 || fg.Submit(decision.Intent{Seq: fd.Seq, Player: fd.Player, Choices: []int{passIdx}}) != nil {
					break
				}
			}
		}
		return false
	})
}

// checkDamageDivision checks the published division against the ask it
// describes: recipients are the attacker's blockers, and each option's shares
// are the ones its label states.
func checkDamageDivision(t *testing.T, g *Game, d *decision.Decision) {
	t.Helper()
	div := d.DamageDivision
	if div == nil || !div.Trample || div.DefenderObj != 0 || div.DefenderPlayer == d.Player || div.FirstStrike {
		t.Fatalf("damage division %+v, want a trampling attack on the other player", div)
	}
	if len(div.Splits) != len(d.Options) || len(div.Recipients) != 2 {
		t.Fatalf("%d splits for %d options, %d recipients", len(div.Splits), len(d.Options), len(div.Recipients))
	}
	for i, r := range div.Recipients {
		if n := g.cardName(g.RefOf(r.Obj)); n != "Llanowar Elves" || r.Lethal != 1 {
			t.Fatalf("recipient %d is %q, lethal %d; want Llanowar Elves, 1", i, n, r.Lethal)
		}
	}
	if div.Recipients[0].Obj == div.Recipients[1].Obj {
		t.Fatal("both recipients are one creature")
	}
	for i, row := range div.Splits {
		want := fmt.Sprintf("%d to Llanowar Elves,%d to Llanowar Elves", row[0], row[1])
		if rest := div.Total - row[0] - row[1]; rest > 0 {
			want += fmt.Sprintf(",%d to p%d", rest, div.DefenderPlayer)
		}
		if d.Options[i].Label != want {
			t.Fatalf("option %d reads %q, its split %q", i, d.Options[i].Label, want)
		}
	}
	c := d.CloneValue()
	c.DamageDivision.Splits[0][0]++
	c.DamageDivision.Recipients[0].Lethal++
	if div.Splits[0][0] == c.DamageDivision.Splits[0][0] || div.Recipients[0].Lethal != 1 {
		t.Fatal("a cloned decision shares its damage division")
	}
}
