package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestEOTEmblemCombatStatic: an until-end-of-turn Effect's CantBlockBy /
// MustAttack static (an UntilEOT emblem; gorge effEffect registers both
// modes as a continuous effect of the Effect's controller) applies with
// no static permanent on the battlefield, relative to the emblem's owner,
// and the cleanup drops it.
func TestEOTEmblemCombatStatic(t *testing.T) {
	deck := []cardset.Entry{{Name: "Plains", Count: 20}}
	set := cardsettest.Set(t, "fdn")
	tbl, _, _, err := set.Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	tbl.Filters = append(tbl.Filters, kop.Filter{Types: kop.TCreature, Ctrl: kop.CtrlYou})
	yours := kop.FilterID(len(tbl.Filters) - 1)
	tbl.Filters = append(tbl.Filters, kop.Filter{Types: kop.TCreature, Ctrl: kop.CtrlOpp})
	theirs := kop.FilterID(len(tbl.Filters) - 1)
	tbl.Emblems = append(tbl.Emblems,
		kop.Emblem{UntilEOT: true, Abilities: []kop.Ability{{Kind: kop.AbStatic, Static: kop.Static{Kind: kop.StatCantBlockBy, Filter: yours}}}},
		kop.Emblem{UntilEOT: true, Abilities: []kop.Ability{{Kind: kop.AbStatic, Static: kop.Static{Kind: kop.StatMustAttack, Filter: theirs}}}})
	e1 := uint8(len(tbl.Emblems) - 1) // emb holds the index + 1
	bear := CardID(len(tbl.Cards))
	tbl.Cards = append(tbl.Cards, kop.CardDef{Name: "Test Bear", Types: kop.TCreature, Power: 2, Toughness: 2})
	sc := newScenTable(t, tbl, Config{NoElide: true})
	if !sc.k.embComb {
		t.Fatal("embComb not prepared")
	}
	a, b := sc.perm(bear, 0), sc.perm(bear, 1)
	s, k := sc.s, sc.k
	if !s.canBlock(k, sc.slot(b), sc.slot(a)) || s.MustAttack(b) {
		t.Fatal("no emblem: the bear blocks and need not attack")
	}
	s.g.emb[0][0], s.g.emb[0][1], s.g.nemb[0] = e1, e1+1, 2 // both emblems owned by player 0
	if s.canBlock(k, sc.slot(b), sc.slot(a)) {
		t.Fatal("CantBlockBy emblem: player 0's creature can't be blocked")
	}
	if s.canBlock(k, sc.slot(a), sc.slot(b)) == false {
		t.Fatal("CantBlockBy emblem must not cover the opponent's attacker")
	}
	if !s.MustAttack(b) || s.MustAttack(a) {
		t.Fatal("MustAttack emblem: the opponent's creature (only) must attack")
	}
	s.cleanupGen(k)
	if s.g.nemb[0] != 0 || !s.canBlock(k, sc.slot(b), sc.slot(a)) || s.MustAttack(b) {
		t.Fatal("the cleanup drops both emblems")
	}
}

// TestCantBlockEmblemMadeOnce: a second "creatures without flying can't block
// this turn" adds nothing and takes no emblem slot, however often it resolves
// (Sundering Eruption); one that remembers an object, or that depends on a
// condition, is counted each time.
func TestCantBlockEmblemMadeOnce(t *testing.T) {
	plain := kop.Emblem{UntilEOT: true, Abilities: []kop.Ability{{Kind: kop.AbStatic, Static: kop.Static{Kind: kop.StatCantBlock, Filter: 1}}}}
	if !emblemIdem(&plain) {
		t.Fatal("the plain emblem is made twice")
	}
	next := kop.Emblem{UntilEOT: true, Forget: 1, Abilities: []kop.Ability{{Kind: kop.AbStatic, Static: kop.Static{Kind: kop.StatStackKw, A: kop.StackKwImprovise}}}}
	if !emblemIdem(&next) {
		t.Fatal("\"the next spell has improvise\" is made twice")
	}
	if next.Forget = 0; emblemIdem(&next) {
		t.Fatal("an improvise grant no cast ends is not the next-spell one")
	}
	remembers, conditional, mixed := plain, plain, plain
	remembers.CaptureRem = true
	conditional.Abilities = []kop.Ability{{Kind: kop.AbStatic, Static: kop.Static{Kind: kop.StatCantBlock, Cond2: 1}}}
	mixed.Abilities = append([]kop.Ability{{Kind: kop.AbStatic, Static: kop.Static{Kind: kop.StatContinuous}}}, plain.Abilities...)
	for name, e := range map[string]*kop.Emblem{"remembers": &remembers, "conditional": &conditional, "mixed": &mixed} {
		if emblemIdem(e) {
			t.Errorf("%s: a second copy is dropped", name)
		}
	}
}
