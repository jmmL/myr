package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

func TestTrampleDivisionMatchesDiracOrderAndAllowsOverride(t *testing.T) {
	t.Parallel()
	reg := testutil.CorpusRegistry(t)
	maw, ok := reg.Lookup("Colossal Dreadmaw")
	if !ok {
		t.Skip("Colossal Dreadmaw not in corpus")
	}
	bear, ok := reg.Lookup("Grizzly Bears")
	if !ok {
		t.Skip("Grizzly Bears not in corpus")
	}

	run := func(pickIdx int) (b1Alive, b2Alive bool, life int32, labels []string) {
		deck0 := append([]*cards.Card{maw}, mountainDeck(t, 39)...)
		deck1 := append([]*cards.Card{bear, bear}, mountainDeck(t, 38)...)
		e := New(seatZeroStart(Config{
			Seed:         85,
			Names:        []string{"a", "b"},
			Decks:        [][]*cards.Card{deck0, deck1},
			Format:       FormatConstructed,
			StartingLife: 20,
		}))
		e.Advance()
		a := moveToBattlefieldByName(t, e, 0, "Colossal Dreadmaw")
		b1 := moveToBattlefieldByName(t, e, 1, "Grizzly Bears")
		b2 := moveToBattlefieldByName(t, e, 1, "Grizzly Bears")
		e.G.Obj(a).IsAttacking = true
		e.G.Obj(a).Attacking = 1
		e.G.Obj(a).BlockedBy = []state.ObjID{b1, b2}
		e.G.Obj(b1).IsBlocking = true
		e.G.Obj(b2).IsBlocking = true

		e.beginCombatPass(false)
		d := e.Pending()
		if d == nil || d.Kind != decision.KChoose || len(d.Options) != 10 {
			t.Fatalf("expected 10 trample division options, got %+v", d)
		}
		for _, o := range d.Options {
			labels = append(labels, o.Label)
		}
		e.handleDamageDivision([]decision.Option{d.Options[pickIdx]})
		e.checkStateBased()
		return e.G.Obj(b1).Zone == state.ZBattlefield, e.G.Obj(b2).Zone == state.ZBattlefield, e.G.Players[1].Life, labels
	}

	b1, b2, life, labels := run(0)
	if b1 || b2 || life != 18 {
		t.Fatalf("opt 0: b1=%v b2=%v life=%d, want both dead and life=18 (labels=%v)", b1, b2, life, labels)
	}
	if want := "2 to Grizzly Bears,2 to Grizzly Bears,2 to "; len(labels[0]) < len(want) || labels[0][:len(want)] != want {
		t.Fatalf("opt 0 label = %q, want prefix %q", labels[0], want)
	}

	b1, b2, life, _ = run(9)
	if b1 || !b2 || life != 20 {
		t.Fatalf("opt 9: b1=%v b2=%v life=%d, want b1 dead, b2 alive, life=20", b1, b2, life)
	}
}

// TestRuleTrampleDivision: the assignment the engine made before it asked (lethal
// to each blocker in order, the rest to the defender) is the option
// RuleTrampleDivision names, and it names none outside such an ask. Recordings
// made before the ask are replayed with it.
func TestRuleTrampleDivision(t *testing.T) {
	t.Parallel()
	reg := testutil.CorpusRegistry(t)
	maw, okM := reg.Lookup("Colossal Dreadmaw")
	bear, okB := reg.Lookup("Grizzly Bears")
	if !okM || !okB {
		t.Skip("Colossal Dreadmaw or Grizzly Bears not in corpus")
	}
	e := New(seatZeroStart(Config{
		Seed:         85,
		Names:        []string{"a", "b"},
		Decks:        [][]*cards.Card{append([]*cards.Card{maw}, mountainDeck(t, 39)...), append([]*cards.Card{bear, bear}, mountainDeck(t, 38)...)},
		Format:       FormatConstructed,
		StartingLife: 20,
	}))
	e.Advance()
	if i, ok := e.RuleTrampleDivision(); ok {
		t.Fatalf("option %d outside a division", i)
	}
	a := moveToBattlefieldByName(t, e, 0, "Colossal Dreadmaw")
	b1 := moveToBattlefieldByName(t, e, 1, "Grizzly Bears")
	b2 := moveToBattlefieldByName(t, e, 1, "Grizzly Bears")
	e.G.Obj(a).IsAttacking = true
	e.G.Obj(a).Attacking = 1
	e.G.Obj(a).BlockedBy = []state.ObjID{b1, b2}
	e.G.Obj(b1).IsBlocking = true
	e.G.Obj(b2).IsBlocking = true
	e.beginCombatPass(false)
	i, ok := e.RuleTrampleDivision()
	if !ok {
		t.Fatalf("no rule assignment among %+v", e.Pending().Options)
	}
	e.handleDamageDivision([]decision.Option{e.Pending().Options[i]})
	e.checkStateBased()
	if e.G.Obj(b1).Zone == state.ZBattlefield || e.G.Obj(b2).Zone == state.ZBattlefield || e.G.Players[1].Life != 18 {
		t.Fatalf("option %d: blockers in zones %v and %v, defender at %d; want both dead and 18", i, e.G.Obj(b1).Zone, e.G.Obj(b2).Zone, e.G.Players[1].Life)
	}
}

// CR 702.19b, 510.1c: one blocker does not take the choice away. A 6/6
// trampler blocked by a 2/2 may deal it 2 to 6.
func TestSoleBlockerTrampleDivision(t *testing.T) {
	t.Parallel()
	reg := testutil.CorpusRegistry(t)
	maw, okM := reg.Lookup("Colossal Dreadmaw")
	bear, okB := reg.Lookup("Grizzly Bears")
	wall, okW := reg.Lookup("Ancient Brontodon")
	if !okM || !okB || !okW {
		t.Skip("cards not in corpus")
	}
	setup := func(t *testing.T, blocker *cards.Card, old bool) (*Engine, state.ObjID) {
		e := New(seatZeroStart(Config{
			Seed:         85,
			Names:        []string{"a", "b"},
			Decks:        [][]*cards.Card{append([]*cards.Card{maw}, mountainDeck(t, 39)...), append([]*cards.Card{blocker}, mountainDeck(t, 39)...)},
			Format:       FormatConstructed,
			StartingLife: 20,
			OldTrample:   old,
		}))
		e.Advance()
		a := moveToBattlefieldByName(t, e, 0, "Colossal Dreadmaw")
		b := moveToBattlefieldByName(t, e, 1, blocker.Faces[0].Name)
		e.G.Obj(a).IsAttacking = true
		e.G.Obj(a).Attacking = 1
		e.G.Obj(a).BlockedBy = []state.ObjID{b}
		e.G.Obj(b).IsBlocking = true
		e.beginCombatPass(false)
		return e, b
	}
	asked := func(e *Engine) bool {
		d := e.Pending()
		return d != nil && len(d.Options) > 0 && d.Options[0].Kind == "division"
	}
	for _, c := range []struct {
		option int
		alive  bool
		life   int32
	}{{0, false, 16}, {4, false, 20}} {
		e, b := setup(t, bear, false)
		if !asked(e) || len(e.Pending().Options) != 5 {
			t.Fatalf("want five splits, got %+v", e.Pending())
		}
		e.handleDamageDivision([]decision.Option{e.Pending().Options[c.option]})
		e.checkStateBased()
		if got := e.G.Obj(b).Zone == state.ZBattlefield; got != c.alive || e.G.Players[1].Life != c.life {
			t.Fatalf("option %d: blocker alive %v, life %d", c.option, got, e.G.Players[1].Life)
		}
	}
	// Power that is no more than lethal leaves one split: not asked.
	if e, _ := setup(t, wall, false); asked(e) {
		t.Fatal("asked with no excess")
	}
	// A recording made before the ask.
	if e, _ := setup(t, bear, true); asked(e) || e.G.Players[1].Life != 16 {
		t.Fatalf("old game: asked %v, life %d", asked(e), e.G.Players[1].Life)
	}
}

// An earlier non-trampler and a later trampler share a 7/7 that blocks two.
// What the first assigns it decides what the trampler owes (CR 702.19b), and a
// deathtouch trampler still owes 1 (CR 702.2c).
func TestSharedBlockerTrampleDivision(t *testing.T) {
	t.Parallel()
	for _, c := range []struct {
		name           string
		keywords       string
		toShared       int32
		trampleOptions int
	}{
		{"all there", "K:Trample\n", 3, 4},
		{"none there", "K:Trample\n", 0, 0},
		{"deathtouch", "K:Trample\nK:Deathtouch\n", 2, 7},
	} {
		e := combatEngine(t)
		first := onBoardReady(t, e, 0, "Name:Ox\nManaCost:2 G\nTypes:Creature Ox\nPT:3/3\nOracle:x\n")
		tr := onBoardReady(t, e, 0, "Name:Wurm\nManaCost:6 G\nTypes:Creature Wurm\nPT:7/7\n"+c.keywords+"Oracle:x\n")
		twins := onBoard(t, e, 1, "Name:Twins\nManaCost:W\nTypes:Creature Soldier\nPT:7/7\nS:Mode$ CanBlockAmount | ValidCard$ Card.Self | Amount$ 1\nOracle:x\n")
		wall := onBoard(t, e, 1, "Name:Wall\nManaCost:W\nTypes:Creature Wall\nPT:0/9\nOracle:x\n")
		for _, id := range []state.ObjID{first, tr} {
			e.G.Obj(id).IsAttacking = true
			e.G.Obj(id).Attacking = 1
		}
		e.G.Obj(first).BlockedBy = []state.ObjID{twins, wall}
		e.G.Obj(tr).BlockedBy = []state.ObjID{twins}
		e.G.Obj(twins).IsBlocking = true
		e.G.Obj(wall).IsBlocking = true
		e.beginCombatPass(false)
		d := e.Pending()
		if d == nil || d.Source != first || len(d.Options) != 4 {
			t.Fatalf("%s: first attacker: %+v", c.name, d)
		}
		pick := -1
		for i, o := range d.Options {
			if int32(o.Amount) == c.toShared {
				pick = i
			}
		}
		e.handleDamageDivision([]decision.Option{d.Options[pick]})
		got := 0
		if d = e.Pending(); d != nil && d.Source == tr && d.Options[0].Kind == "division" {
			got = len(d.Options)
		}
		if got != c.trampleOptions {
			t.Fatalf("%s: trampler has %d splits, want %d", c.name, got, c.trampleOptions)
		}
	}
}

// The trampler first: a later non-trampler can only assign the shared 7/7, so
// the trampler owes it 2 less.
func TestSharedBlockerCountsLaterForcedDamage(t *testing.T) {
	t.Parallel()
	e := combatEngine(t)
	tr := onBoardReady(t, e, 0, "Name:Wurm\nManaCost:6 G\nTypes:Creature Wurm\nPT:7/7\nK:Trample\nOracle:x\n")
	bear := onBoardReady(t, e, 0, "Name:Bear\nManaCost:1 G\nTypes:Creature Bear\nPT:2/2\nOracle:x\n")
	twins := onBoard(t, e, 1, "Name:Twins\nManaCost:W\nTypes:Creature Soldier\nPT:7/7\nS:Mode$ CanBlockAmount | ValidCard$ Card.Self | Amount$ 1\nOracle:x\n")
	for _, id := range []state.ObjID{tr, bear} {
		e.G.Obj(id).IsAttacking = true
		e.G.Obj(id).Attacking = 1
		e.G.Obj(id).BlockedBy = []state.ObjID{twins}
	}
	e.G.Obj(twins).IsBlocking = true
	e.beginCombatPass(false)
	if d := e.Pending(); d == nil || d.Source != tr || len(d.Options) != 3 {
		t.Fatalf("trampler: %+v", d)
	}
}
