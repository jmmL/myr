package oracle

import (
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/engine/rules"
)

// TestRosheenManaPaysTriggerX: "you may pay {X}" is a cost that contains {X}, so Rosheen's
// mana pays it as the trigger resolves (CR 106.6, 118.12). Decree of Justice is cycled with
// three Plains beside an untapped Rosheen and one X card in hand: X goes from 0 to 2. With
// the kernel's read of the resolving cost off (DebugNoResolvingX) the lockstep must diverge.
func TestRosheenManaPaysTriggerX(t *testing.T) {
	deck := []cardset.Entry{{Name: "Rosheen, Roaring Prophet", Count: 1}, {Name: "Decree of Justice", Count: 1}, {Name: "Meltdown", Count: 1}, {Name: "Plains", Count: 15}}
	start := &rules.StartSpec{Seats: []rules.StartSeat{{Battlefield: []int{0, 3, 4, 5}, Hand: []int{1, 2}}, {Battlefield: []int{0}}}}
	set, tbl, m0 := buildRevealMatchup(t, "reveal-trigx", deck, []cardset.Entry{{Name: "Plains", Count: 15}}, start)
	for _, autopay := range []bool{false, true} {
		for _, mutate := range []bool{false, true} {
			m := *m0
			cfg := Config{GorgeAutopaySurface: autopay}
			k, err := SetSide(set, tbl, cfg)(&m, 1)
			if err != nil {
				t.Fatal(err)
			}
			maxX := -1
			pol := PolicyFunc(func(p *PickCtx) Canon {
				if strings.HasPrefix(p.D.Options[0].String(), "choose:x(") {
					maxX = len(p.D.Options) - 1
				}
				for _, c := range p.D.Options {
					if c.Kind() == ActActivate && m.InstanceCard(int(c.Src())) == "Decree of Justice" {
						return c
					}
				}
				return p.D.Options[len(p.D.Options)-1]
			})
			dirac.DebugNoResolvingX = mutate
			res := Lockstep(&m, 1, k, pol, RunConfig{Config: cfg, MaxDecisions: 60, MaxTurns: 2})
			dirac.DebugNoResolvingX = false
			CloseSide(k)
			switch {
			case mutate && res.Div == nil:
				t.Errorf("autopay %v: the mutation does not diverge", autopay)
			case !mutate && res.Div != nil:
				t.Errorf("autopay %v: diverged at %d: %v", autopay, res.Div.At, res.Div)
			case !mutate && maxX != 2:
				t.Errorf("autopay %v: X goes to %d, want 2", autopay, maxX)
			}
		}
	}
}
