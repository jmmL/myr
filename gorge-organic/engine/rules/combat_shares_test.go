package rules

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// sharesBoard is a 6/6 trampler, or with vanilla set an Ancient Brontodon
// (9/9), blocked by five 2/2s, at its damage: 210 or 715 splits and more.
func sharesBoard(t *testing.T, vanilla, old bool) (*Engine, state.ObjID, []state.ObjID) {
	t.Helper()
	reg := testutil.CorpusRegistry(t)
	name := "Colossal Dreadmaw"
	if vanilla {
		name = "Ancient Brontodon"
	}
	atk, okA := reg.Lookup(name)
	bear, okB := reg.Lookup("Grizzly Bears")
	if !okA || !okB {
		t.Skip("cards not in corpus")
	}
	e := New(seatZeroStart(Config{
		Seed:         85,
		Names:        []string{"a", "b"},
		Decks:        [][]*cards.Card{append([]*cards.Card{atk}, mountainDeck(t, 39)...), append([]*cards.Card{bear, bear, bear, bear, bear}, mountainDeck(t, 35)...)},
		Format:       FormatConstructed,
		StartingLife: 20,
		OldTrample:   old,
	}))
	e.Advance()
	a := moveToBattlefieldByName(t, e, 0, name)
	var bs []state.ObjID
	for range 5 {
		b := moveToBattlefieldByName(t, e, 1, "Grizzly Bears")
		e.G.Obj(b).IsBlocking = true
		bs = append(bs, b)
	}
	e.G.Obj(a).IsAttacking, e.G.Obj(a).Attacking = true, 1
	e.G.Obj(a).BlockedBy = slices.Clone(bs)
	e.beginCombatPass(false)
	return e, a, bs
}

// CR 510.1c: a division with too many splits to list is asked share by share,
// the rule's own share first, and dealt as answered.
func TestDivisionTooLargeToListIsAskedByShares(t *testing.T) {
	t.Parallel()
	for _, c := range []struct {
		name  string
		picks []int32 // the shares, in order; the last is what is left
		alive []bool
	}{
		{"all to the last two", []int32{0, 0, 0, 4, 5}, []bool{true, true, true, false, false}},
		{"one each", []int32{1, 1, 1, 1, 5}, []bool{true, true, true, true, false}},
		{"all to the first", []int32{9}, []bool{false, true, true, true, true}},
	} {
		e, a, bs := sharesBoard(t, true, false)
		for i, want := range c.picks {
			if i == len(bs)-1 {
				break // not asked
			}
			d := e.Pending()
			if d == nil || d.Player != 0 || d.Source != a || d.Options[0].Kind != "division" {
				t.Fatalf("%s: share %d not asked: %+v", c.name, i+1, d)
			}
			if r, ok := e.RuleTrampleDivision(); !ok || r != 0 {
				t.Fatalf("%s: the rule's option is %d %v", c.name, r, ok)
			}
			j := slices.IndexFunc(d.Options, func(o decision.Option) bool { return o.Amount == int(want) })
			e = e.Clone() // the answers so far are the clone's too
			e.handleDamageDivision([]decision.Option{d.Options[j]})
		}
		e.checkStateBased()
		for i, b := range bs {
			if got := e.G.Obj(b).Zone == state.ZBattlefield; got != c.alive[i] {
				t.Fatalf("%s: blocker %d alive %v", c.name, i+1, got)
			}
		}
	}
}

// The first answers throughout deal what a game from before the question dealt,
// which is not asked.
func TestFirstSharesAreTheOldAssignment(t *testing.T) {
	t.Parallel()
	for _, vanilla := range []bool{false, true} {
		var got [2][]int32
		for i, old := range []bool{false, true} {
			e, _, bs := sharesBoard(t, vanilla, old)
			asks := 0
			for e.choosing == chooseDamageDivision {
				asks++
				e.handleDamageDivision(e.Pending().Options[:1])
			}
			if (asks == 0) != old {
				t.Fatalf("old %v: %d asks", old, asks)
			}
			for _, b := range bs {
				got[i] = append(got[i], e.G.Obj(b).Damage)
			}
			got[i] = append(got[i], e.G.Players[1].Life)
		}
		if !slices.Equal(got[0], got[1]) {
			t.Fatalf("dealt %v, before %v", got[0], got[1])
		}
	}
}
