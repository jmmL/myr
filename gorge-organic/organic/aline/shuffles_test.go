package aline

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
)

func TestLikeOrder(t *testing.T) {
	for _, c := range []struct {
		name            string
		lib, real, want []dirac.Obj
	}{
		{"the same cards", []dirac.Obj{1, 2, 3, 4}, []dirac.Obj{3, 1, 4, 2}, []dirac.Obj{3, 1, 4, 2}},
		{"a card fewer", []dirac.Obj{1, 2, 4}, []dirac.Obj{3, 1, 4, 2}, []dirac.Obj{1, 4, 2}},
		{"a card more, on the bottom", []dirac.Obj{1, 2, 3, 9}, []dirac.Obj{3, 2, 1}, []dirac.Obj{3, 2, 1, 9}},
		{"a card more, on top", []dirac.Obj{9, 1, 2, 3}, []dirac.Obj{3, 2, 1}, []dirac.Obj{9, 3, 2, 1}},
	} {
		if got := likeOrder(c.lib, c.real); !slices.Equal(got, c.want) {
			t.Errorf("%s: %v, want %v", c.name, got, c.want)
		}
	}
}

// Another line from an early position of a saved game (TEACH_REC), whose random numbers have gone another way, meets the game's own shuffles.
func TestFollowGameShuffles(t *testing.T) {
	rig := newTeachRig(t, 4)
	g := rig.start(t)
	const from = 12
	for _, in := range rig.ins[:from] {
		if err := g.Submit(in); err != nil {
			t.Fatal(err)
		}
	}
	real, err := GameShuffles(g.Fork().(*adapter.Game), rig.ins[from:])
	if err != nil {
		t.Fatal(err)
	}
	total := len(real.seat[0]) + len(real.seat[1])
	if total == 0 {
		t.Skip("the game has no shuffles")
	}
	// The same answers with another chance: every shuffle is still the game's.
	for _, follow := range []bool{true, false} {
		h := g.Fork().(*adapter.Game)
		if follow {
			real.Follow(h)
		}
		inner, n, same := h.OnShuffle, [2]int{}, 0
		h.OnShuffle = func(s *dirac.State, p uint8) {
			if inner != nil {
				inner(s, p)
			}
			if n[p] < len(real.seat[p]) && slices.Equal(s.LibraryOrder(p), real.seat[p][n[p]].order) {
				same++
			}
			n[p]++
		}
		h.OnPlay = func(s *dirac.State, _ dirac.Action) { s.ReseedChance(uint64(s.RNGDraws())+7, 7) }
		for _, in := range rig.ins[from:] {
			if h.Submit(in) != nil {
				break
			}
		}
		if follow && same != total {
			t.Errorf("%d of the game's %d shuffles came back", same, total)
		}
		if !follow && same > 0 {
			t.Errorf("%d shuffles came back unasked", same)
		}
	}
	t.Logf("%d and %d shuffles", len(real.seat[0]), len(real.seat[1]))
}
