package rules

// A mana ability that sacrifices another permanent pays an "unless you pay"
// cost (CR 605.3a, 118.12a): the offer counts it, and counts each permanent
// once (CR 701.21a).

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/state"
)

const (
	usTower = "Name:Gallows Tower\nManaCost:no cost\nTypes:Land\n" +
		"A:AB$ Mana | Cost$ T | Produced$ C\n" +
		"A:AB$ Mana | Cost$ T Sac<1/Creature> | Produced$ B | Amount$ 2\nOracle:x\n"
	usAltar = "Name:Slab\nManaCost:3\nTypes:Artifact\nA:AB$ Mana | Cost$ Sac<1/Creature> | Produced$ C | Amount$ 2\nOracle:x\n"
	usSpawn = "Name:Hatchling\nManaCost:no cost\nTypes:Creature\nPT:0/1\nA:AB$ Mana | Cost$ Sac<1/CARDNAME> | Produced$ C\nOracle:x\n"
	usBear  = "Name:Plain Bear\nManaCost:1 G\nTypes:Creature Bear\nPT:2/2\nOracle:x\n"
)

func TestUnlessCostPaidByOtherSacrifice(t *testing.T) {
	t.Parallel()
	for _, c := range []struct {
		name  string
		board []string
		cost  string
		want  bool
	}{
		{"a tower and a creature", []string{usTower, usBear}, "2", true},
		{"black mana", []string{usTower, usBear}, "B B", true},
		{"no creature", []string{usTower}, "2", false},
		{"one tower taps once", []string{usTower, usBear, usBear}, "3", false},
		{"two towers, one creature", []string{usTower, usTower, usBear}, "3", true},
		{"one creature is sacrificed once", []string{usTower, usTower, usBear}, "4", false},
		{"two towers, two creatures", []string{usTower, usTower, usBear, usBear}, "4", true},
		{"an altar once for each creature", []string{usAltar, usBear, usBear}, "4", true},
		{"an altar has no third creature", []string{usAltar, usBear, usBear}, "5", false},
		{"a creature that paid for itself is gone", []string{usTower, usSpawn}, "3", false},
		{"but another is not", []string{usTower, usSpawn, usBear}, "3", true},
	} {
		e, _, _ := newFixtureDeck(t, 4222, usBear)
		for _, src := range c.board {
			onBoardCard(t, e, state.PlayerID(0), card(t, src))
		}
		if got := e.UnlessCostPayable(0, c.cost); got != c.want {
			t.Errorf("%s: a cost of %q payable %v, want %v", c.name, c.cost, got, c.want)
		}
	}
}
