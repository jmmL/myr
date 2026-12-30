package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
)

// Party Thrasher's ruling (2024-06-07): "If you sacrifice Party Thrasher while
// casting a noncreature spell from exile (to activate a mana ability, for
// example), the spell won't have convoke when you pay its costs unless it has
// convoke some other way." The announced creatures then pay nothing and stay
// untapped (CR 601.2h, 702.51a); a cost the mana can't cover reverses the cast
// (CR 733.1).
func TestConvokeEndsWithItsGrant(t *testing.T) {
	t.Parallel()
	const rite = "Name:Test Rite\nManaCost:3\nTypes:Sorcery\nA:SP$ Draw | NumCards$ 1\nOracle:x\n"
	const granter = "Name:Test Thrasher\nManaCost:R\nTypes:Creature Lizard\nPT:1/4\n" +
		"S:Mode$ Continuous | Affected$ Card.YouCtrl+nonCreature | AffectedZone$ Stack | AddKeyword$ Convoke | Description$ x\nOracle:x\n"
	const altarSrc = "Name:Test Tower\nTypes:Artifact\nA:AB$ Mana | Cost$ T Sac<1/Creature> | Produced$ B | SpellDescription$ One black.\nOracle:x\n"
	for _, tc := range []struct {
		name  string
		lands int
		other bool // the altar takes another creature, and the grant stays
		cast  bool
	}{
		{"the lands pay the rest", 2, false, true},
		{"the lands are one short", 1, false, false},
		{"the grant stays", 0, true, true},
	} {
		e, _, spell := newFixtureDeck(t, 9702, rite)
		toMain1(t, e)
		thrasher := onBoardReady(t, e, 0, granter)
		helpers := []state.ObjID{onBoardReady(t, e, 0, apaDrone), onBoardReady(t, e, 0, apaDrone)}
		spare := onBoardReady(t, e, 0, apaDrone)
		altar := onBoard(t, e, 0, altarSrc)
		var lands []state.ObjID
		for range tc.lands {
			lands = append(lands, onBoard(t, e, 0, "Name:Mountain\nTypes:Basic Land Mountain\nOracle:({T}: Add {R}.)\n"))
		}
		for _, o := range ppPriority(t, e).Options {
			if o.Kind == "cast" && o.Obj == spell {
				submitChoices(t, e, o.Index)
				break
			}
		}
		var picks []int
		for _, o := range e.Pending().Options {
			if o.Kind == "convoke_generic" && (o.Obj == helpers[0] || o.Obj == helpers[1]) {
				picks = append(picks, o.Index)
			}
		}
		if len(picks) != 2 {
			t.Fatalf("%s: want both drones among the convoke options: %+v", tc.name, e.Pending())
		}
		submitChoices(t, e, picks...)
		submitChoices(t, e, activateOption(t, e, altar))
		victim := thrasher
		if tc.other {
			victim = spare
		}
		for _, o := range e.Pending().Options {
			if o.Kind == "sacrifice" && o.Obj == victim {
				submitChoices(t, e, o.Index)
				break
			}
		}
		if e.G.Obj(victim).Zone == state.ZBattlefield {
			t.Fatalf("%s: the altar's sacrifice was not made: %+v", tc.name, e.Pending())
		}
		for d := e.Pending(); d != nil && d.Kind == decision.KChoose; d = e.Pending() {
			submitChoices(t, e, 0)
		}
		if got := e.G.Obj(spell).Zone == state.ZStack; got != tc.cast {
			t.Errorf("%s: cast %v, want %v", tc.name, got, tc.cast)
		}
		for _, h := range helpers {
			if got := e.G.Obj(h).Tapped; got != tc.other {
				t.Errorf("%s: a convoking creature is tapped %v, want %v", tc.name, got, tc.other)
			}
		}
		for _, l := range lands {
			if tc.cast && !tc.other && !e.G.Obj(l).Tapped {
				t.Errorf("%s: a land the cost needs is untapped", tc.name)
			}
		}
	}
}
