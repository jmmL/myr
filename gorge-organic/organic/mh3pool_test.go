package organic

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestMH3PoolKeepsFDNBLB (MH3 pipeline): pool fdnblbmh3 appends MH3 after fdnblb, so every fdnblb row keeps its
// CardID and name, and with cards_compat "fdn,fdnblb" a net trained on fdnblb (compat fdn) reads every one of its
// cards exactly as before; the exp 227 extra rows need no compat.
func TestMH3PoolKeepsFDNBLB(t *testing.T) {
	cardsettest.Require(t, "fdn")
	pool := func(name string) *kop.Table {
		s, err := cardset.ByName(name)
		if err != nil {
			t.Fatal(err)
		}
		p, err := s.Pool()
		if err != nil {
			t.Fatal(err)
		}
		return p
	}
	fdn, fb, fbm := pool("fdn"), pool("fdnblb"), pool("fdnblbmh3")
	if len(fbm.Cards) <= len(fb.Cards) {
		t.Fatalf("fdnblbmh3 has %d rows, fdnblb %d: nothing added", len(fbm.Cards), len(fb.Cards))
	}
	for c := range fb.Cards {
		if a, b := fb.CardName(kop.CardID(c)), fbm.CardName(kop.CardID(c)); a != b {
			t.Fatalf("row %d: fdnblb %q, fdnblbmh3 %q", c, a, b)
		}
	}
	want := BuildCardTables(fb)
	if _, err := want.KeepRows(BuildCardTables(fdn)); err != nil {
		t.Fatal(err)
	}
	got := BuildCardTables(fbm)
	if _, err := got.KeepRows(BuildCardTables(fb)); err != nil {
		t.Fatal(err)
	}
	if _, err := got.KeepRows(BuildCardTables(fdn)); err != nil {
		t.Fatal(err)
	}
	n := want.N
	same := func(a, b []float32, k int) bool {
		for i := 0; i < n*k; i++ {
			if a[i] != b[i] {
				return false
			}
		}
		return true
	}
	sameI := func(a, b []int32, k int) bool {
		for i := 0; i < n*k; i++ {
			if a[i] != b[i] {
				return false
			}
		}
		return true
	}
	if !same(want.CardF, got.CardF, CardNF) || !sameI(want.AbI, got.AbI, MaxAb*AbNI) || !same(want.AbF, got.AbF, MaxAb*AbNF) ||
		!sameI(want.InsI, got.InsI, MaxAb*MaxIns*InsNI) || !same(want.InsF, got.InsF, MaxAb*MaxIns*InsNF) {
		t.Fatal("fdnblb rows read differently on fdnblbmh3 with cards_compat fdn,fdnblb")
	}
	wx, gx := BuildCardTablesX(fb), BuildCardTablesX(fbm)
	if !sameI(wx.CardXI, gx.CardXI, CardXNI) || !sameI(wx.FXI, gx.FXI, MaxAb*FSlots*FXNI) || !same(wx.FXF, gx.FXF, MaxAb*FSlots*FXNF) {
		t.Fatal("exp 227 extra rows of fdnblb cards differ on fdnblbmh3")
	}
	t.Logf("fdn %d, fdnblb %d, fdnblbmh3 %d rows", len(fdn.Cards), len(fb.Cards), len(fbm.Cards))
}
