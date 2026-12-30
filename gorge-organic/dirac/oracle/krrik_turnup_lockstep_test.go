package oracle

import (
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

// TestKrrikTurnsManifestedCardsUp: a manifested or cloaked creature card turned
// face up for its mana cost beside K'rrik, Son of Yawgmoth (each {B} may be 2
// life, CR 107.4f, 116.2b, 701.40b), or for a printed Phyrexian pip without
// him. Every game follows gorge, whose turn-ups are counted by the pips paid.
func TestKrrikTurnsManifestedCardsUp(t *testing.T) {
	const krrik = "K'rrik, Son of Yawgmoth"
	deck := []cardset.Entry{
		{Name: krrik, Count: 5}, {Name: "Soul Summons", Count: 6}, {Name: "Cryptic Coat", Count: 2},
		{Name: "Dark Ritual", Count: 6}, {Name: "Walking Corpse", Count: 3}, {Name: "Vampire Nighthawk", Count: 3},
		{Name: "Nip Gwyllion", Count: 3}, {Name: "Vault Skirge", Count: 2},
		{Name: "Swamp", Count: 4}, {Name: "Plains", Count: 4}, {Name: "Island", Count: 2},
	}
	faces := map[uint8]int{}
	pol := func(seed uint64) Policy {
		up, any := FaceDownPolicy(castFirstPolicy(seed)), RandomPolicy(seed)
		return PolicyFunc(func(c *PickCtx) Canon {
			if c.G != nil && c.G.Pending() != nil && strings.HasSuffix(c.G.Pending().Prompt, "turn face up") {
				pick := any.Pick(c)
				faces[pick.Mode()]++
				return pick
			}
			return up.Pick(c)
		})
	}
	if got := pairPlay(t, [2][]cardset.Entry{deck, deck}, 60, "", true, pol); got.clean != 60 {
		t.Errorf("%d of 60 games clean", got.clean)
	}
	t.Logf("turn-up pips by face: %v", faces)
	if faces[2] == 0 || faces[7] == 0 {
		t.Error("the games paid no turn-up's {B} both ways")
	}
}

// TestKrrikBesideTheManifestersOfMH3: the two MH3 cards that manifest play
// beside K'rrik and follow gorge.
func TestKrrikBesideTheManifestersOfMH3(t *testing.T) {
	deck := []cardset.Entry{
		{Name: "K'rrik, Son of Yawgmoth", Count: 3}, {Name: "Guardian of the Forgotten", Count: 5},
		{Name: "Kozilek, the Broken Reality", Count: 5}, {Name: "Battlegrowth", Count: 4}, {Name: "Murder", Count: 4},
		{Name: "Dark Ritual", Count: 5}, {Name: "Sol Ring", Count: 4}, {Name: "Swamp", Count: 5}, {Name: "Plains", Count: 3}, {Name: "Forest", Count: 2},
	}
	if got := pairPlay(t, [2][]cardset.Entry{deck, deck}, 40, "", true, func(s uint64) Policy { return FaceDownPolicy(castFirstPolicy(s)) }); got.clean != 40 {
		t.Errorf("%d of 40 games clean", got.clean)
	}
}
