package organic

import (
	"fmt"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestUnionPoolKeepsFDN (exp 217): the FDN+BLB union pool (pools/fdnblb) keeps every FDN pool row where it was, with
// the same name and the same exported card program, so a net trained on FDN reads FDN cards identically on it; new
// cards only add rows after them.
func TestUnionPoolKeepsFDN(t *testing.T) {
	cardsettest.Require(t, "fdn")
	fdn, err := cardset.ByName("fdn")
	if err != nil {
		t.Fatal(err)
	}
	uni, err := cardset.ByName("fdnblb")
	if err != nil {
		t.Fatal(err)
	}
	ft, err := fdn.Pool()
	if err != nil {
		t.Fatal(err)
	}
	ut, err := uni.Pool()
	if err != nil {
		t.Fatal(err)
	}
	if len(ut.Cards) <= len(ft.Cards) {
		t.Fatalf("union pool has %d rows, fdn %d: nothing added", len(ut.Cards), len(ft.Cards))
	}
	fc, uc := BuildCardTables(ft), BuildCardTables(ut)
	bad, raw := 0, 0
	for c := 0; c < fc.N; c++ {
		if fn, un := ft.CardName(kop.CardID(c)), ut.CardName(kop.CardID(c)); fn != un {
			t.Errorf("row %d: fdn %q, union %q", c, fn, un)
			bad++
			continue
		}
		A, I := MaxAb, MaxIns
		if where := diffAt(c, fc, uc, A, I); where != "" {
			raw++ // expected only in ins_f feature 2: an op's C operand is a table index that shifts as the pool grows
			if !strings.Contains(where, "ins_f") || !strings.Contains(where, "feature 2 ") {
				t.Errorf("row %d %q: raw export differs outside the C operand: %s", c, ft.CardName(kop.CardID(c)), where)
				bad++
			}
		}
		if bad > 20 {
			t.Fatal("too many differences")
		}
	}
	n, err := uc.KeepRows(fc) // what Env does with cards_compat "fdn"
	if err != nil {
		t.Fatal(err)
	}
	if n != raw {
		t.Errorf("KeepRows changed %d rows, %d differed", n, raw)
	}
	for c := 0; c < fc.N; c++ {
		if where := diffAt(c, fc, uc, MaxAb, MaxIns); where != "" {
			t.Errorf("row %d after KeepRows: %s", c, where)
		}
	}
	for c := 0; c < fc.N; c++ { // support carries over
		if i, ok := fdn.Lookup(ft.CardName(kop.CardID(c))); ok {
			j, ok2 := uni.Lookup(ft.CardName(kop.CardID(c)))
			if !ok2 || fdn.Status(i) != uni.Status(j) {
				t.Errorf("%q: fdn status %v, union %v (found %v)", ft.CardName(kop.CardID(c)), fdn.Status(i), uni.Status(j), ok2)
			}
		}
	}
	t.Logf("fdn rows %d, union rows %d, raw rows differing in the C operand %d (restored by KeepRows)", fc.N, uc.N, raw)
}

// diffAt names the first differing exported number of card c: table, ability, step, feature, both values.
func diffAt(c int, f, u *CardTables, A, I int) string {
	cmpf := func(name string, a, b []float32, per int, lo, hi int) string {
		for i := lo; i < hi; i++ {
			if a[i] != b[i] {
				k := i - lo
				return fmt.Sprintf("%s unit %d feature %d (units: abilities for ab_*, ability*%d+step for ins_*): fdn %v union %v", name, k/per, k%per, I, a[i], b[i])
			}
		}
		return ""
	}
	cmpi := func(name string, a, b []int32, per int, lo, hi int) string {
		for i := lo; i < hi; i++ {
			if a[i] != b[i] {
				k := i - lo
				return fmt.Sprintf("%s unit %d feature %d (units: abilities for ab_*, ability*%d+step for ins_*): fdn %v union %v", name, k/per, k%per, I, a[i], b[i])
			}
		}
		return ""
	}
	for _, s := range []string{
		cmpf("card_f", f.CardF, u.CardF, CardNF, c*CardNF, (c+1)*CardNF),
		cmpi("ab_i", f.AbI, u.AbI, AbNI, c*A*AbNI, (c+1)*A*AbNI),
		cmpf("ab_f", f.AbF, u.AbF, AbNF, c*A*AbNF, (c+1)*A*AbNF),
		cmpi("ins_i", f.InsI, u.InsI, InsNI, c*A*I*InsNI, (c+1)*A*I*InsNI),
		cmpf("ins_f", f.InsF, u.InsF, InsNF, c*A*I*InsNF, (c+1)*A*I*InsNF),
	} {
		if s != "" {
			return s
		}
	}
	return ""
}
