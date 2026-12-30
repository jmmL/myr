package oracle

import (
	"fmt"
	"slices"
	"strconv"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/state"
)

// lastLifeBoards: seat 0 at 1 life casts a spell that a land dealing it damage would pay for. The rules allow that (CR 601.2g,
// 704.3), but both engines first look for the payment that leaves the player alive, through each kind of source their planners
// don't price, and die only when there is none.
var lastLifeBoards = []lastLifeBoard{
	{"tap_another", `"Barbarian Ring","Springleaf Drum","Grizzly Bears"`, "Lightning Bolt", 1},
	{"granted_mh3", `"Barbarian Ring","Path of Annihilation","Glaring Fleshraker"`, "Lightning Bolt", 1}, // all draftable in MH3
	{"granted", `"Karplusan Forest","Cryptolith Rite","Grizzly Bears"`, "Lightning Bolt", 1},
	{"counter", `"City of Brass","Gemstone Mine"`, "Lightning Bolt", 1},
	{"filter", `"Barbarian Ring","School of the Unseen","Island","Island"`, "Lightning Bolt", 1},
	{"filter_and_tap_another", `"Barbarian Ring","School of the Unseen","Island","Island","Springleaf Drum","Grizzly Bears"`, "Lightning Bolt", 1},
	// the first script found leaves a rest that only the City pays
	{"script_then_rest", `"City of Brass","Springleaf Drum","Grizzly Bears","Gemstone Mine"`, "Boros Charm", 1},
	{"counter_then_rest", `"City of Brass","Gemstone Mine","Gemstone Mine"`, "Boros Charm", 1},
	// X = 1 needs the painful land too
	{"x_tap_another", `"Karplusan Forest","Springleaf Drum","Grizzly Bears"`, "Blaze", 0},
	{"x_counter", `"City of Brass","Gemstone Mine"`, "Blaze", 0},
	// Phyrexian pips: gorge plans the cost without them, so nothing is tapped before the cast
	{"phyrexian_tap_another", `"City of Brass","Springleaf Drum","Grizzly Bears"`, "Gut Shot", 0},
	{"phyrexian_counter", `"City of Brass","Gemstone Mine"`, "Gut Shot", 0},
	{"phyrexian_filter", `"City of Brass","School of the Unseen","Island","Island"`, "Gut Shot", 0},
	{"phyrexian_two_pips", `"City of Brass","Swamp","Swamp","Springleaf Drum","Grizzly Bears"`, "Dismember", 0},
	// gorge pays for an ability as its planner says, whatever it costs
	{"ability", `"City of Brass","Springleaf Drum","Grizzly Bears","Shivan Dragon"`, "Shivan Dragon", 0},
	{"ability_counter", `"City of Brass","Gemstone Mine","Shivan Dragon"`, "Shivan Dragon", 0},
	{"ability_filter", `"Barbarian Ring","School of the Unseen","Island","Island","Shivan Dragon"`, "Shivan Dragon", 0},
	{"ability_script", `"City of Brass","Springleaf Drum","Grizzly Bears","Gemstone Mine","Gemstone Mine","Mountain","Azure Mage"`, "Azure Mage", 0},
	{"phyrexian_ability", `"City of Brass","Springleaf Drum","Grizzly Bears","Moltensteel Dragon"`, "Moltensteel Dragon", 0},
	{"twobrid", `"City of Brass","Plains","Plains","Springleaf Drum","Grizzly Bears"`, "Spectral Procession", 0},
	// the {U} floats, and the player (the board takes the last option) then names {G}
	{"hybrid", `"Karplusan Forest","Springleaf Drum","Grizzly Bears"`, "Slippery Bogle", 0},
	{"hybrid_counter", `"Karplusan Forest","Gemstone Mine"`, "Slippery Bogle", 0},
	{"hybrid_granted", `"Karplusan Forest","Cryptolith Rite","Grizzly Bears"`, "Slippery Bogle", 0},
	{"hybrid_city", `"City of Brass","Springleaf Drum","Grizzly Bears"`, "Slippery Bogle", 0},
	// nothing else pays: legal all the same
	{"only_deadly", `"City of Brass"`, "Lightning Bolt", 0},
	{"script_only_deadly", `"City of Brass","Springleaf Drum","Grizzly Bears"`, "Boros Charm", 0},
}

type lastLifeBoard struct {
	name, field, card string
	life              int32 // seat 0's afterwards
}

func (b lastLifeBoard) start() fuzzFaultBoard {
	if strings.Contains(b.field, strconv.Quote(b.card)) { // its ability
		return fuzzFaultBoard{name: b.name, focus: b.card, card: b.card, zone: state.ZBattlefield, want: true, p0: fmt.Sprintf(`"life":1,"battlefield":[%s],"hand":["Plains"]`, b.field)}
	}
	return fuzzFaultBoard{name: b.name, focus: b.card, card: b.card, zone: state.ZHand, want: true, paid: true,
		p0: fmt.Sprintf(`"life":1,"battlefield":[%s],"hand":[%q]`, b.field, b.card)}
}

func TestLastLifeBoardsLockstep(t *testing.T) {
	t.Parallel()
	c, err := OpenCorpus(corpusDirOrSkip(t), "")
	if err != nil {
		t.Fatal(err)
	}
	for _, b := range lastLifeBoards {
		for _, autopay := range []bool{true, false} {
			t.Run(fmt.Sprintf("%s_autopay%v", b.name, autopay), func(t *testing.T) {
				t.Parallel()
				b, start := b, b.start()
				if autopay && (slices.Contains([]string{"Boros Charm", "Blaze", "Slippery Bogle"}, b.card)) {
					start.want, start.paid, b.life = false, false, 1 // (gorge's autopay surface leaves out {X}, hybrid pips, and a cast only a script pays)
				}
				g := fuzzFaultBoardLockstep(t, c, start, autopay)
				if l := g.E.G.Players[0].Life; l != b.life {
					t.Errorf("%d life left, want %d", l, b.life)
				}
			})
		}
	}
}

// TestLastLifeBoardsMutation: dirac without the change parts from gorge on every board with a payment that spares the player.
func TestLastLifeBoardsMutation(t *testing.T) {
	c, err := OpenCorpus(corpusDirOrSkip(t), "")
	if err != nil {
		t.Fatal(err)
	}
	dirac.DebugPrefixSpendsLife = true
	defer func() { dirac.DebugPrefixSpendsLife = false }()
	for _, b := range lastLifeBoards {
		if res, _, _, _ := playFuzzFaultBoard(t, c, b.start(), false); (res.Div != nil) != (b.life > 0 || slices.Contains([]string{"Blaze", "Slippery Bogle", "Spectral Procession"}, b.card)) {
			t.Errorf("%s: parts %v", b.name, res.Div != nil)
		}
	}
}
