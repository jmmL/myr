package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
	v "github.com/adams-shaun/gorge/dirac/vanilla"
)

// TestReversedCastGivesBackBothTurns: a graveyard cast through one once-per-turn
// permission (Muldrotha) for another effect's once-per-turn alternative (As
// Foretold) spends both turns, and a reversal gives both back (CR 733.1).
func TestReversedCastGivesBackBothTurns(t *testing.T) {
	tbl, zeroC, _, _, _ := mayPlayHandAltTable()
	tbl.Cards[zeroC].Abilities[0].Static.Zone = kop.ZoneGraveyard
	permC := CardID(len(tbl.Cards))
	tbl.Cards = append(tbl.Cards, kop.CardDef{Name: "Test Grave Permission", Types: kop.TEnchantment,
		Abilities: []kop.Ability{{Kind: kop.AbStatic, Static: kop.Static{
			Kind: kop.StatMayPlayFrom, Zone: kop.ZoneGraveyard, StFlags: kop.StOncePerTurn}}}})
	sc := newScenTable(t, tbl, Config{NoElide: true})
	s := sc.s
	sc.perm(zeroC, 0)
	sc.perm(permC, 0)
	o := sc.obj(v.ThinkTwice, 0)
	s.place(o, kop.ZoneGraveyard, false)
	if _, alt := handAltOpts(t, sc, o); !alt {
		t.Fatal("precondition: the {0} cast from the graveyard is not offered")
	}
	s.beginCast(sc.k, o, castMayPlay|castFree, zeroAltTgt)
	if s.g.nused != 2 {
		t.Fatalf("the cast spent %d turns, want both effects'", s.g.nused)
	}
	s.reverseCast(sc.k)
	if s.g.nused != 0 {
		t.Fatalf("%d turns still spent after the cast was reversed", s.g.nused)
	}
}
