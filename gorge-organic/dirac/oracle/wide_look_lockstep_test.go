package oracle

import (
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
)

// wideLook watches the games of one deck for the widest look at, or exile
// from, a library.
type wideLook struct {
	hold   string // a spell castFirstPolicy casts only with 25 nonland permanents out
	ask    int    // the most cards one arrange or choose decision offered
	exiled int    // the most cards in one player's exile
}

func (w *wideLook) policy(seed uint64) Policy {
	cast := castFirstPolicy(seed)
	return PolicyFunc(func(c *PickCtx) Canon {
		if c.G != nil {
			if d := c.G.Pending(); d != nil && (d.Kind == decision.KArrange || d.Kind == decision.KChoose && strings.HasPrefix(d.Prompt, "Look at the top")) {
				w.ask = max(w.ask, len(d.Options))
			}
			for p := range state.PlayerID(2) {
				w.exiled = max(w.exiled, len(c.G.E.G.Zone(state.ZExile, p)))
			}
		}
		if w.hold == "" || c.G == nil {
			return cast.Pick(c)
		}
		d := *c.D
		d.Options = nil
		for _, a := range c.D.Options {
			if a.Kind() == ActCast && w.early(c, a) {
				continue
			}
			d.Options = append(d.Options, a)
		}
		held := &PickCtx{D: &d, G: c.G, Seq: c.Seq}
		return cast.Pick(held)
	})
}

// early reports whether a casts the held spell with fewer than 25 nonland
// permanents out.
func (w *wideLook) early(c *PickCtx, a Canon) bool {
	o, ok := c.G.GorgeOption(a)
	if !ok || c.G.E.G.Obj(o.Obj).Face().Name != w.hold {
		return false
	}
	n := 0
	for _, id := range c.G.E.G.Zone(state.ZBattlefield, c.G.Pending().Player) {
		if c.G.E.G.Obj(id).Face().Name != "Island" {
			n++
		}
	}
	return n < 25
}

// Hundred-card decks whose cards look at, find or exile more of a library than
// the 24 cards the look window once held (16 for a scry, surveil or
// rearrange): gorge and the kernel agree decision by decision and no game stops.
func TestWideLookLockstep(t *testing.T) {
	const wide = 25
	free := []cardset.Entry{
		{Name: "Ornithopter", Count: 14}, {Name: "Phyrexian Walker", Count: 14}, {Name: "Darksteel Relic", Count: 14},
		{Name: "Spellbook", Count: 14}, {Name: "Thoughtcast", Count: 20}, {Name: "Island", Count: 14},
	}
	for _, c := range []struct {
		name string
		hold string
		deck []cardset.Entry
		wide func(w *wideLook) int
	}{
		{"Ulamog exiles half a library", "", []cardset.Entry{
			{Name: "Ulamog, the Defiler", Count: 30}, {Name: "Sol Ring", Count: 30}, {Name: "Plains", Count: 40},
		}, func(w *wideLook) int { return w.exiled }},
		{"a surveil's piles", "Cerebral Download", append([]cardset.Entry{
			{Name: "Cerebral Download", Count: 10},
		}, free...), func(w *wideLook) int { return w.ask }},
		{"a dig's rest is ordered", "Machinate", append([]cardset.Entry{
			{Name: "Machinate", Count: 10},
		}, free...), func(w *wideLook) int { return w.ask }},
		{"a search finds any number", "", []cardset.Entry{
			{Name: "Trench Gorger", Count: 15}, {Name: "Sol Ring", Count: 15}, {Name: "Island", Count: 70},
		}, func(w *wideLook) int { return w.exiled }},
	} {
		t.Run(c.name, func(t *testing.T) {
			t.Parallel()
			w := wideLook{hold: c.hold}
			got := pairPlay(t, [2][]cardset.Entry{c.deck, c.deck}, 12, "", true, w.policy)
			t.Logf("widest ask %d, most exiled %d", w.ask, w.exiled)
			if got.clean != 12 || len(got.full) != 0 {
				t.Errorf("%d of 12 games clean, at capacity %v", got.clean, got.full)
			}
			if c.wide(&w) < wide {
				t.Errorf("no game reaches %d cards", wide)
			}
		})
	}
}
