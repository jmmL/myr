package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/rules/pay"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// TestColourNoSourceMakesIsShort: Bloom Tender adds one mana of each color among its controller's permanents, so beside no black one
// it makes no {B} for Dismember's {B/P}{B/P} (CR 107.4f, 119.4). At 1 or 2 life neither pip can be paid with life, at 3 or 4 one can.
func TestColourNoSourceMakesIsShort(t *testing.T) {
	t.Parallel()
	reg := testutil.CorpusRegistry(t)
	forests := []string{"Bloom Tender", "Forest", "Forest"}
	for _, tc := range []struct {
		life  int32
		board []string
		want  bool
	}{
		{1, forests, false}, {2, forests, false}, {3, forests, false}, {5, forests, true},
		{1, append([]string{"Nadier's Nightblade"}, forests...), false}, // one {B}
		{3, append([]string{"Nadier's Nightblade"}, forests...), true},
		{1, append([]string{"Nadier's Nightblade", "Swamp"}, forests...), true},
		{1, append([]string{"Bloom Tender", "Nadier's Nightblade"}, forests...), true}, // two Tenders
		{1, append([]string{"Swamp", "City of Brass"}, forests...), true},
		// an ability that doesn't tap its source is used again
		{1, []string{"Phyrexian Altar", "Forest", "Llanowar Elves"}, true},
		{1, []string{"Pentad Prism", "Forest", "Forest"}, true},
		{1, []string{"Bloom Tender", "Forest", "Swamp", "Solar Transformer"}, false}, // no {E}
	} {
		deck := []*cards.Card{lookup(t, reg, "Dismember"), lookup(t, reg, "Grizzly Bears")}
		for _, n := range tc.board {
			deck = append(deck, lookup(t, reg, n))
		}
		e := corpusEngine(t, reg, deck, nil)
		if e.G.Active != 0 {
			passUntil(t, e, func() bool { return e.G.Active == 0 && e.G.Step == state.StepMain1 })
		}
		spell := moveByName(t, e, 0, "Dismember", state.ZHand)
		for _, n := range append([]string{"Grizzly Bears"}, tc.board...) {
			o := e.G.Obj(moveByName(t, e, 0, n, state.ZBattlefield))
			o.SummonSick, o.Tapped = false, false
			if n == "Pentad Prism" {
				o.AddCounter("CHARGE", 2)
			}
		}
		e.G.Players[0].Life = tc.life
		e.pending = nil
		e.Advance()
		if d := e.Pending(); d == nil || d.Kind != decision.KPriority {
			t.Fatalf("pending = %+v, want priority", d)
		}
		out, _ := e.potentialPlayVerdictShared(0, decision.Option{Kind: "cast", Obj: spell}, nil)
		if got := out.Reason != pay.ReasonInsufficient; got != tc.want {
			t.Errorf("life %d, %v: Dismember offered %v, want %v", tc.life, tc.board, got, tc.want)
		}
	}
}
