package oracle

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

// TestOverloadedFromExileLockstep plays Fangs of Kalonia overloaded from exile, with the
// convoke Party Thrasher grants, beside its plain cast that the mana pool pays (CR 601.2f,
// 702.96a, 702.51a). The gorge side priced both at the plain {1}{G} and hid creatures the
// overload cost of {4}{G}{G} lets the caster tap.
func TestOverloadedFromExileLockstep(t *testing.T) {
	deck := []cardset.Entry{{Name: "Party Thrasher", Count: 8}, {Name: "Fangs of Kalonia", Count: 10}, {Name: "Llanowar Elves", Count: 8},
		{Name: "Mountain", Count: 7}, {Name: "Forest", Count: 7}}
	opp := []cardset.Entry{{Name: "Grizzly Bears", Count: 18}, {Name: "Forest", Count: 22}}
	pairPlay(t, [2][]cardset.Entry{deck, opp}, 40, "", true, func(seed uint64) Policy { return combatPolicy(seed, nil) })
}
