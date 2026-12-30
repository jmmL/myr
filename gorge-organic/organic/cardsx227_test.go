package organic

import (
	"crypto/sha256"
	"encoding/binary"
	"math"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestCardsXStableAcrossPools (exp 227): the extra card rows name subtypes and filter words by stable ids, so the
// FDN rows of the FDN+BLB union pool equal the FDN pool's exactly (no cards_compat needed), and the extra rows tell
// apart cards the first export reads as identical.
func TestCardsXStableAcrossPools(t *testing.T) {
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
	ft, ut := pool("fdn"), pool("fdnblb")
	fx, ux := BuildCardTablesX(ft), BuildCardTablesX(ut)
	eqI := func(a, b []int32) bool {
		for i := range a {
			if a[i] != b[i] {
				return false
			}
		}
		return true
	}
	eqF := func(a, b []float32) bool {
		for i := range a {
			if a[i] != b[i] {
				return false
			}
		}
		return true
	}
	bad := 0
	ab := MaxAb * FSlots
	for c := 0; c < fx.N; c++ {
		if !eqI(fx.CardXI[c*CardXNI:(c+1)*CardXNI], ux.CardXI[c*CardXNI:(c+1)*CardXNI]) ||
			!eqI(fx.FXI[c*ab*FXNI:(c+1)*ab*FXNI], ux.FXI[c*ab*FXNI:(c+1)*ab*FXNI]) ||
			!eqF(fx.FXF[c*ab*FXNF:(c+1)*ab*FXNF], ux.FXF[c*ab*FXNF:(c+1)*ab*FXNF]) {
			if bad < 5 {
				t.Errorf("row %d %s: extra rows differ between fdn and fdnblb", c, ft.CardName(kop.CardID(c)))
			}
			bad++
		}
	}
	// Distinct rows before and after.
	for _, p := range []struct {
		name string
		t    *kop.Table
		x    *CardTablesX
	}{{"fdn", ft, fx}, {"fdnblb", ut, ux}} {
		ct := BuildCardTables(p.t)
		old, both := map[[32]byte]int{}, map[[32]byte]int{}
		withSub, filters, subF := 0, 0, 0
		for c := 0; c < ct.N; c++ {
			h := sha256.New()
			put := func(f []float32) {
				for _, v := range f {
					binary.Write(h, binary.LittleEndian, math.Float32bits(v))
				}
			}
			puti := func(v []int32) { binary.Write(h, binary.LittleEndian, v) }
			put(ct.CardF[c*CardNF : (c+1)*CardNF])
			puti(ct.AbI[c*MaxAb*AbNI : (c+1)*MaxAb*AbNI])
			put(ct.AbF[c*MaxAb*AbNF : (c+1)*MaxAb*AbNF])
			puti(ct.InsI[c*MaxAb*MaxIns*InsNI : (c+1)*MaxAb*MaxIns*InsNI])
			put(ct.InsF[c*MaxAb*MaxIns*InsNF : (c+1)*MaxAb*MaxIns*InsNF])
			var k1 [32]byte
			copy(k1[:], h.Sum(nil))
			old[k1]++
			puti(p.x.CardXI[c*CardXNI : (c+1)*CardXNI])
			puti(p.x.FXI[c*ab*FXNI : (c+1)*ab*FXNI])
			put(p.x.FXF[c*ab*FXNF : (c+1)*ab*FXNF])
			var k2 [32]byte
			copy(k2[:], h.Sum(nil))
			both[k2]++
			if p.x.CardXI[c*CardXNI] != 0 {
				withSub++
			}
			for s := 0; s < ab; s++ {
				r := c*ab + s
				if p.x.FXF[r*FXNF+97] != 0 {
					filters++
					if p.x.FXI[r*FXNI+1] != 0 || p.x.FXI[r*FXNI+2] != 0 || p.x.FXI[r*FXNI+6] != 0 {
						subF++
					}
				}
			}
		}
		if len(both) < len(old) {
			t.Errorf("%s: extra rows merged distinct cards (%d -> %d)", p.name, len(old), len(both))
		}
		t.Logf("%s: %d rows, distinct %d -> %d with the extra rows; %d cards with subtypes; %d filters, %d naming a subtype",
			p.name, ct.N, len(old), len(both), withSub, filters, subF)
	}
	if bad > 0 {
		t.Fatalf("%d fdn rows differ on fdnblb", bad)
	}
}
