package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/state"
)

// K'rrik, Son of Yawgmoth and a {B/G} symbol. The ruling (2019-08-23): "If a
// cost contains a mana symbol that may be paid in multiple ways, such as
// {B/R}, {B/P}, or {2/B}, you choose how you'll pay it before you do so. If you
// choose to pay {B} this way, K'rrik's ability allows you to pay life rather
// than pay that mana."
func TestKrrikPaysTheBlackHalfOfAHybridPip(t *testing.T) {
	t.Parallel()
	for _, tc := range []struct {
		name, mana string
		first      []string // the hybrid pip's halves
		pick       int
		second     []string // the {B} chosen: mana or life
		pick2      int
		life       int32
		left       int32
	}{
		{"no mana: black half, two life", "", []string{"pay_B"}, 0, []string{"pay_life"}, 0, 18, 0},
		{"green mana: the green half costs no life", "G", []string{"pay_B", "pay_G"}, 1, nil, 0, 20, 0},
		{"green mana: the black half still costs life", "G", []string{"pay_B", "pay_G"}, 0, []string{"pay_life"}, 0, 18, 1},
		{"black mana: life may be paid instead", "B", []string{"pay_B"}, 0, []string{"pay_B", "pay_life"}, 1, 18, 1},
		{"black mana: or the mana", "B", []string{"pay_B"}, 0, []string{"pay_B", "pay_life"}, 0, 20, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			e, _ := krrikEngine(t)
			e.G.Players[0].Life = 20
			e.G.Players[0].Pool = state.Mana{}
			o := e.G.AddObject(card(t, "Name:Half Black\nManaCost:BG\nTypes:Sorcery\nA:SP$ Draw | NumCards$ 1\nOracle:x\n"), 0)
			e.G.SetZone(state.ZHand, 0, append(e.G.Zone(state.ZHand, 0), o.ID))
			addMana(t, e, 0, tc.mana)
			opt := -1
			for _, x := range e.Pending().Options {
				if x.Kind == "cast" && x.Obj == o.ID {
					opt = x.Index
				}
			}
			if opt < 0 {
				t.Fatalf("not offered: %+v", e.Pending().Options)
			}
			submitChoices(t, e, opt)
			ask := func(want []string) {
				t.Helper()
				d := e.Pending()
				if len(d.Options) != len(want) {
					t.Fatalf("asked %+v, want %v", d.Options, want)
				}
				for i, w := range want {
					if d.Options[i].Kind != w {
						t.Fatalf("asked %+v, want %v", d.Options, want)
					}
				}
			}
			ask(tc.first)
			submitChoices(t, e, tc.pick)
			if tc.second != nil {
				ask(tc.second)
				submitChoices(t, e, tc.pick2)
			}
			if got := e.G.Players[0].Life; got != tc.life {
				t.Errorf("life %d, want %d", got, tc.life)
			}
			if got := e.G.Players[0].Pool.Total(); got != tc.left {
				t.Errorf("%d mana left, want %d", got, tc.left)
			}
			if o.Zone != state.ZStack {
				t.Errorf("zone %s, want the stack", o.Zone)
			}
		})
	}
}
