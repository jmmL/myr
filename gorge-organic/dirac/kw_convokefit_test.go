package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// convokeFitBoards are Party Thrasher boards (noncreature spells cast from exile have convoke) and whether card can be cast from
// exile in mode there: some creature must be kept back for its mana or for Phyrexian Tower.
var convokeFitBoards = []struct {
	name, card string
	mode       uint8
	board      []string
	want       bool
}{
	{"Tower makes the only {B}", "Mindless Conscription", castMayPlay, []string{"Party Thrasher", "Phyrexian Tower", "Party Thrasher", "Serra Angel"}, true},
	{"Tower and a land", "Mindless Conscription", castMayPlay, []string{"Party Thrasher", "Phyrexian Tower", "Island", "Serra Angel"}, true},
	{"Tower, one short", "Mindless Conscription", castMayPlay, []string{"Party Thrasher", "Phyrexian Tower"}, false},
	{"Dryad makes the {B}", "Mindless Conscription", castMayPlay, []string{"Party Thrasher", "Nightshade Dryad", "Island"}, true},
	{"Dryad does not tap twice", "Mindless Conscription", castMayPlay, []string{"Party Thrasher", "Nightshade Dryad"}, false},
	{"Dryad taps for mana, then Tower takes it", "Fell the Profane", castMayPlay, []string{"Party Thrasher", "Nightshade Dryad", "Phyrexian Tower"}, true},
	{"Dryad makes the {W}", "Expel the Unworthy", castMayPlay | 1, []string{"Party Thrasher", "Mountain", "Forest", "Nightshade Dryad", "Serra Angel"}, true},
	{"Spawn makes the {W}, then {C}", "Orim's Chant", castMayPlay | 1, []string{"Party Thrasher", offerSpawn, "Path of Annihilation", "Serra Angel"}, true},
	{"Spawn makes a mana, then {C}, of a kicked cost", "Expel the Unworthy", castMayPlay | 1, []string{"Party Thrasher", "Path of Annihilation", "Serra Angel", "Plains", offerSpawn}, true},
	{"a Spawn does not convoke and make {C}", "Expel the Unworthy", castMayPlay | 1, []string{"Party Thrasher", offerSpawn, offerTreasure, "Serra Angel"}, false},
	{"a hybrid pip", "Glasswing Grace", castMayPlay, []string{"Party Thrasher", "Phyrexian Tower", "Party Thrasher", "Island", "Serra Angel"}, true},
}

// exileScen is aeScen for a card in exile that p0 may play this turn.
func exileScen(t *testing.T, cfg Config, board []string, card string) (*scen, map[string]CardID, Obj) {
	t.Helper()
	sc, id, o := aeScen(t, cfg, board, "hand", card)
	s := sc.s
	s.detach(o)
	s.place(o, kop.ZoneExile, false)
	*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0, turn: mayWord(s.turn)}
	s.g.nmay++
	return sc, id, o
}

// TestConvokeKeepsManaSources: a spell with convoke is offered when a split of the creatures between convoke and mana pays for it,
// on both menus, and some line of answers completes it.
func TestConvokeKeepsManaSources(t *testing.T) {
	for _, c := range convokeFitBoards {
		for i, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
			sc, _, o := exileScen(t, cfg, c.board, c.card)
			act := MakeAction(AkCast, TCode(o), 0, c.mode)
			var d Decision
			sc.s.StepInto(&d)
			got := coverOpts(&d)[act]
			if got != c.want {
				t.Errorf("%s (menu %d): offered %v, want %v", c.name, i, got, c.want)
			}
			if !got {
				continue
			}
			var row coverRow
			r := coverRNG(7)
			coverFinish(sc.s, new(State), 0, act, &r, &row, "")
			if row.reversed+row.stalled != 0 {
				t.Errorf("%s (menu %d): never completed %s%s", c.name, i, row.exRv, row.exSt)
			}
		}
	}
}
