package adapter

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/decision"
)

// A counterspell's options carry the ids of the stack items the view shows, so the page
// can mark the item itself and take a click on it.
func TestCounterspellTargetsTheStackItem(t *testing.T) {
	asked := false
	mh3LabelGames(t, map[string]int{"Island": 22, "Essence Scatter": 18}, map[string]int{"Forest": 20, "Llanowar Elves": 20}, func(g *Game) bool {
		d := g.Pending()
		if d.Kind != decision.KTarget {
			return false
		}
		v := seatView(g, d.Player)
		onStack := map[uint32]bool{}
		for _, s := range v.Stack {
			onStack[uint32(s.ID)] = true
		}
		for _, o := range d.Options {
			if o.Kind == "spell" {
				asked = true
				if !onStack[uint32(o.Obj)] {
					t.Errorf("%q has id %d, the stack shows %v", o.Label, o.Obj, onStack)
				}
			}
		}
		return asked
	})
	if !asked {
		t.Fatal("no game targeted a spell")
	}
}

// A redirect says so: the page marks its options as targets by these words.
func TestRedirectAsksForANewTarget(t *testing.T) {
	asked := false
	labelGames(t, "stackrewrite", map[string]int{"Mountain": 22, "Bolt Bend": 18}, map[string]int{"Mountain": 20, "Lightning Bolt": 20}, func(g *Game) bool {
		if g.d.Sub != dirac.ChKsrTarget {
			return false
		}
		asked = true
		if p := g.Pending().Prompt; p != "Choose new target" {
			t.Errorf("prompt %q", p)
		}
		return true
	})
	if !asked {
		t.Fatal("no game redirected a spell")
	}
}

// "Draw up to two cards" is a count: it does not name the cards on top of the library.
func TestDrawUpToNamesNoCard(t *testing.T) {
	asked := false
	labelGames(t, "mbc", map[string]int{"Island": 22, "Arcane Denial": 18}, map[string]int{"Mountain": 20, "Lightning Bolt": 20}, func(g *Game) bool {
		if g.d.Sub != dirac.ChDrawUpto {
			return false
		}
		asked = true
		d := g.Pending()
		if d.Prompt != "Draw up to 2 card(s)?" {
			t.Errorf("prompt %q", d.Prompt)
		}
		for _, o := range d.Options {
			if o.Label != "a card" {
				t.Errorf("option %q", o.Label)
			}
		}
		return true
	})
	if !asked {
		t.Fatal("no game asked")
	}
}
