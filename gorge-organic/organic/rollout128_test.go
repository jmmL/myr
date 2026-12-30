package organic

import (
	"fmt"
	"math"
	"os"
	"sync"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// TestPlayoutRollout (exp 128): a play-out rollout network that is the seat's own network changes nothing; another
// network changes the play-outs (Q sums and model steps) while the seat's model still proposes the candidates.
func TestPlayoutRollout(t *testing.T) {
	a3, a4 := "../../organic/runs/069-speed/a3.orgw", "../../organic/runs/074-a4/A/final.orgw"
	for _, p := range []string{a3, a4} {
		if _, err := os.Stat(p); err != nil {
			t.Skip("exports not found: ", p)
		}
	}
	gemmPlain = true
	defer func() { gemmPlain = false }()
	play := func(roll string) (Stats, map[int][]string) {
		var mu sync.Mutex
		picks := map[int][]string{}
		st, _, _ := runPlayoutEnv(t, false, func(c *Config) {
			c.GoNet = []string{a3}
			if roll != "" {
				c.PlayoutRollout = []string{roll}
			}
		}, func(e *Env) {
			e.pickHook = func(deal int, a dirac.Action, q []float64) {
				mu.Lock()
				defer mu.Unlock()
				line := fmt.Sprint(a)
				for _, x := range q {
					line += fmt.Sprintf(" %x", math.Float64bits(x))
				}
				picks[deal] = append(picks[deal], line)
			}
		})
		clearWall(&st)
		return st, picks
	}
	base, bp := play("")
	same, sp := play(a3)
	if base != same || fmt.Sprint(bp) != fmt.Sprint(sp) {
		t.Fatalf("own network as rollout changed the search:\n%+v\n%+v", base, same)
	}
	other, op := play(a4)
	if fmt.Sprint(op) == fmt.Sprint(bp) {
		t.Fatalf("a4 as rollout left every Q sum unchanged")
	}
	if other.PoEvals == base.PoEvals {
		t.Fatalf("a4 as rollout played exactly as many imagined moves (%d) as a3", base.PoEvals)
	}
	t.Logf("a3 plays: %d decisions, %d play-outs, %d moves; a4 plays: %d decisions, %d play-outs, %d moves",
		base.PoDecisions, base.PoPlayouts, base.PoEvals, other.PoDecisions, other.PoPlayouts, other.PoEvals)
}
