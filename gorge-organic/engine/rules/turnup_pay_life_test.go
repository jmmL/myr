package rules

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// TestManifestTurnUpBesideKrrik: "For each {B} in a cost, you may pay 2 life
// rather than pay that mana" covers the mana cost a manifested card is turned
// face up for (CR 701.40b, 116.2b): the player says how each {B} is paid
// (CR 107.4f, 601.2b), and only a payable face is offered (CR 119.4).
func TestManifestTurnUpBesideKrrik(t *testing.T) {
	t.Parallel()
	reg := searchTestRegistry(t)
	for _, tc := range []struct {
		name, card, mana string
		life             int32
		krrik            bool
		faces            []string // of the first pip; nil: the turn-up is not offered
		pick             []string
		lost, floating   int32
	}{
		{"life though {B} floats", "Walking Corpse", "CB", 20, true, []string{"pay_B", "pay_life"}, []string{"pay_life"}, 2, 1},
		{"mana", "Walking Corpse", "CB", 20, true, []string{"pay_B", "pay_life"}, []string{"pay_B"}, 0, 0},
		{"no {B}", "Walking Corpse", "C", 20, true, []string{"pay_life"}, []string{"pay_life"}, 2, 0},
		{"1 life is not 2", "Walking Corpse", "C", 1, true, nil, nil, 0, 0},
		{"no K'rrik, no life", "Walking Corpse", "C", 20, false, nil, nil, 0, 0},
		{"two {B}, one paid with life", "Vampire Nighthawk", "CB", 20, true, []string{"pay_B", "pay_life"}, []string{"pay_life", "pay_B"}, 2, 0},
		{"{B/P} answered {B} is mana", "K'rrik, Son of Yawgmoth", "BBBBBB", 20, true, []string{"pay_B", "pay_life"}, []string{"pay_B", "pay_B", "pay_life"}, 2, 0},
		{"a printed Phyrexian pip", "Vault Skirge", "CB", 20, false, []string{"pay_B", "pay_life"}, []string{"pay_life"}, 2, 1},
	} {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			e, cfg := manifestEngine(t, reg, tc.card, "K'rrik, Son of Yawgmoth")
			if tc.krrik {
				k := searchMoveByName(t, e, "K'rrik, Son of Yawgmoth", state.ZHand)
				e.emit(events.Event{Kind: events.MoveZone, Obj: k, From: state.ZHand, To: state.ZBattlefield})
			}
			id := manifestCard(t, e, 0, tc.card)
			if tc.life != 20 {
				e.emit(events.Event{Kind: events.LifeChange, Player: 0, Amount: tc.life - 20})
			}
			addMana(t, e, 0, tc.mana)
			if tc.faces == nil {
				if o := manifestTurnUpOptions(t, e, id); len(o) != 0 {
					t.Fatalf("offered: %+v", o)
				}
				return
			}
			submitManifestTurnUp(t, e, id, "manifest")
			if got := payFaceKinds(e.Pending()); !slices.Equal(got, tc.faces) {
				t.Fatalf("faces %v, want %v", got, tc.faces)
			}
			for i, k := range tc.pick {
				if i == 2 && len(e.Pending().Options) != 1 {
					t.Errorf("last pip: faces %v, want %s alone: the mana is spoken for", payFaceKinds(e.Pending()), k)
				}
				pickKind(t, e, k)
			}
			pl := &e.G.Players[0]
			if e.G.Obj(id).FaceDown || pl.Life != tc.life-tc.lost || pl.Pool.Total() != tc.floating {
				t.Errorf("face down %v, life %d, floating %d; want face up, %d, %d",
					e.G.Obj(id).FaceDown, pl.Life, pl.Pool.Total(), tc.life-tc.lost, tc.floating)
			}
			replayCheck(t, e, cfg)
		})
	}
}
