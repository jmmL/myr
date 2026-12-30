package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// The {B/P} copy of a table with K'rrik is registered with it and released
// with it. (Its index is stored plus one: a copy given index 0, which an earlier
// table had freed, read as "no copy", and K'rrik's controller could not pay life.)
func TestPayLifeBlackTableRegistry(t *testing.T) {
	plain := &kop.Table{Cards: []kop.CardDef{{Name: "Plain"}}}
	mk := func() *kop.Table {
		cd := kop.CardDef{Name: "Grantor", Abilities: []kop.Ability{{Kind: kop.AbStatic, Static: kop.Static{Kind: kop.StatPayLifeBlack}}}}
		cd.Cost.Pips[kop.B] = 1
		return &kop.Table{Cards: []kop.CardDef{cd}}
	}
	registerTable(plain)
	before := RegisteredTables()
	for n := 0; n < 4; n++ {
		g := mk()
		i := registerTable(g)
		k := prepChunks[i/tableChunk].Load()[i%tableChunk]
		if k.blackTbl == 0 {
			t.Fatal("no {B/P} copy")
		}
		tw := prepChunks[(k.blackTbl-1)/tableChunk].Load()[(k.blackTbl-1)%tableChunk]
		if !tw.t.Cards[0].Cost.Phyrexian() || g.Cards[0].Cost.Phyrexian() {
			t.Fatal("the copy's {B} pip is not Phyrexian, or the table's own is")
		}
		if RegisteredTables() != before+2 {
			t.Fatalf("%d tables, want %d", RegisteredTables(), before+2)
		}
		ReleaseTable(g)
		if RegisteredTables() != before {
			t.Fatalf("%d tables after the release, want %d", RegisteredTables(), before)
		}
	}
	ReleaseTable(plain)
}
