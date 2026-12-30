package oracle

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

// TestOverloadBesideGrantedMana: Path of Annihilation's Eldrazi Spawns make
// any colour and are sacrificed for {C}, and Fangs of Kalonia is cast for its
// overload cost ({4}{G}{G}) from them.
func TestOverloadBesideGrantedMana(t *testing.T) {
	deck := []cardset.Entry{
		{Name: "Path of Annihilation", Count: 8}, {Name: "Malevolent Rumble", Count: 8}, {Name: "Fangs of Kalonia", Count: 9},
		{Name: "Forest", Count: 13}, {Name: "Island", Count: 2},
	}
	got := pairPlay(t, [2][]cardset.Entry{deck, deck}, 60, "", true, func(seed uint64) Policy { return castFirstPolicy(seed) })
	if got.clean != 60 {
		t.Errorf("%d of 60 games clean", got.clean)
	}
}
