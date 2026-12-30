package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
)

const (
	improviseSpareSpellSrc = "Name:Whirling Shell\nManaCost:5 U\nTypes:Sorcery\nK:Improvise\nA:SP$ Draw | NumCards$ 1\nOracle:x\n"
	improviseTwoManaSrc    = "Name:Twin Stone\nManaCost:3\nTypes:Artifact\nA:AB$ Mana | Cost$ T | Produced$ C | Amount$ 2 | SpellDescription$ x\nOracle:x\n"
	improviseBlueManaSrc   = "Name:Blue Stone\nManaCost:0\nTypes:Artifact\nA:AB$ Mana | Cost$ T | Produced$ U | SpellDescription$ x\nOracle:x\n"
	improviseTaxSrc        = "Name:Tax Stone\nManaCost:2\nTypes:Artifact\nS:Mode$ RaiseCost | ValidCard$ Card | Type$ Spell | Amount$ 1 | Description$ x\nOracle:x\n"
	improviseIslandSrc     = "Name:Island\nTypes:Basic Land Island\nOracle:x\n"
)

// TestImproviseSparesManaArtifact: the player chooses which artifacts improvise
// (CR 702.126a), so an artifact that makes {C}{C}, or the only {U}, is tapped
// for mana when the cast can't be paid otherwise, and improvise pays a cost
// increase too (CR 601.2f). The planned cast is offered
// and goes through with the artifacts that make no mana announced.
func TestImproviseSparesManaArtifact(t *testing.T) {
	t.Parallel()
	for _, c := range []struct {
		name  string
		mana  []string // in battlefield order, before the plain artifacts
		plain int
		want  bool
	}{
		{"two-mana artifact", []string{improviseIslandSrc, improviseTwoManaSrc}, 3, true},
		{"one mana short", []string{improviseIslandSrc, improviseTwoManaSrc}, 2, false},
		{"only blue source", []string{improviseBlueManaSrc}, 5, true},
		{"two two-mana artifacts", []string{improviseTwoManaSrc, improviseIslandSrc, improviseTwoManaSrc}, 1, true},
		{"a cost increase", []string{improviseIslandSrc, improviseTaxSrc}, 5, true},
		{"a cost increase, one short", []string{improviseIslandSrc, improviseTaxSrc}, 4, false},
		{"only blue source, one short", []string{improviseBlueManaSrc}, 4, false},
	} {
		t.Run(c.name, func(t *testing.T) {
			e, _, spell := newFixtureDeck(t, 9611, improviseSpareSpellSrc)
			toMain1(t, e)
			var mana, plain []state.ObjID
			for _, src := range c.mana {
				id := onBoard(t, e, 0, src)
				e.G.Obj(id).SummonSick = false
				if src == improviseTaxSrc {
					plain = append(plain, id)
				} else {
					mana = append(mana, id)
				}
			}
			for range c.plain {
				plain = append(plain, onBoard(t, e, 0, plainArtifactSrc))
			}
			e.pending = nil
			e.askPriority(0)
			d := e.Pending()
			d.PaymentActions = e.PaymentActionsForPriority(0, d.Seq)
			var act *decision.PaymentAction
			for i := range d.PaymentActions {
				if d.PaymentActions[i].Cast.Object == spell && len(d.PaymentActions[i].Plans) != 0 {
					act = &d.PaymentActions[i]
				}
			}
			if (act != nil) != c.want {
				t.Fatalf("planned cast offered = %v, want %v", act != nil, c.want)
			}
			if act == nil {
				return
			}
			if err := e.Submit(decision.Intent{Seq: d.Seq, Player: 0, Payment: &decision.PaymentSelection{ActionID: act.ID, Plan: act.Plans[0]}}); err != nil {
				t.Fatalf("Submit planned improvise cast: %v", err)
			}
			q := e.Pending()
			var picks []int
			for j, o := range q.Options {
				for _, id := range plain {
					if o.Kind == "improvise_generic" && o.Obj == id {
						picks = append(picks, j)
					}
				}
			}
			submitChoices(t, e, picks...)
			if e.cast != nil || e.G.Obj(spell).Zone != state.ZStack {
				t.Fatalf("cast did not complete: zone=%s pending=%+v", e.G.Obj(spell).Zone, e.Pending())
			}
			for _, id := range append(mana, plain...) {
				if !e.G.Obj(id).Tapped {
					t.Errorf("%s not tapped", e.G.Obj(id).Face().Name)
				}
			}
		})
	}
}
