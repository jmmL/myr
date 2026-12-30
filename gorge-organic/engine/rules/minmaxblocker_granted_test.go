package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// Full Steam Ahead: "Until end of turn, each creature you control gets +2/+2 and
// gains trample and 'This creature can't be blocked by more than one creature.'"
// (CR 509.1b). The granted bound holds on the caster's creatures only, and only
// this turn.
func TestFullSteamAheadGrantsMaxOneBlocker(t *testing.T) {
	t.Parallel()
	reg := testutil.CorpusRegistry(t)
	spell := searchCorpusCard(t, reg, "Full Steam Ahead")
	bear := card(t, staticBearFixture)
	setup := func(t *testing.T) (*Engine, state.ObjID, state.ObjID) {
		e, _ := restrictionGame(t, 7311,
			[][]*cards.Card{{spell}, nil},
			[][]*cards.Card{{bear}, {bear, bear}})
		id := findAndMoveToHand(t, e, 0, "Full Steam Ahead")
		addMana(t, e, 0, "GGGGG")
		cast := -1
		for _, o := range e.Pending().Options {
			if o.Obj == id {
				cast = o.Index
			}
		}
		if cast < 0 {
			t.Fatalf("Full Steam Ahead is not offered: %+v", e.Pending().Options)
		}
		submitChoices(t, e, cast)
		passUntilStackEmpty(t, e, 20)
		mine := e.G.Zone(state.ZBattlefield, 0)[0]
		if e.Power(mine) != 4 {
			t.Fatalf("precondition: the spell did not resolve, the bear's power is %d", e.Power(mine))
		}
		return e, mine, e.G.Zone(state.ZBattlefield, 1)[0]
	}
	for n, legal := range map[int]bool{0: true, 1: true, 2: false} {
		e, mine, _ := setup(t)
		d := minMaxBlockDecision(t, e, mine)
		if len(d.Options) != 2 || d.Options[0].MaxBlockers != 1 {
			t.Fatalf("want both blockers offered with a bound of one: %+v", d.Options)
		}
		if err := submitBlocks(t, e, d, n); (err == nil) != legal {
			t.Fatalf("%d blockers: err %v, want legal=%v", n, err, legal)
		}
	}
	e, mine, theirs := setup(t)
	if _, _, _, ok, _ := e.minMaxBlockerBounds(theirs); ok {
		t.Fatal("the opponent's creature gained the bound")
	}
	passUntilTurn(t, e, e.G.Turn+1)
	if _, _, _, ok, _ := e.minMaxBlockerBounds(mine); ok {
		t.Fatal("the bound outlived the turn")
	}
}
