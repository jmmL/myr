package dirac

import (
	"math/rand/v2"
	"reflect"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// RegisterBuilt takes the prep that the pair guard made when the card set built the
// table: it is the one a fresh prepare makes, and it is taken once, for that table only.
func TestRegisterBuiltTakesTheGuardsPrep(t *testing.T) {
	for _, pool := range []string{"fdn", "fdnblbmh3"} {
		set := cardsettest.Set(t, pool)
		r := rand.New(rand.NewPCG(1, 2))
		deck := func() (d []cardset.Entry) {
			for range 20 {
				d = append(d, cardset.Entry{Name: set.Names()[r.IntN(set.NumCards())], Count: 2})
			}
			return d
		}
		taken := 0
		for range 150 {
			tbl, _, _, err := set.Matchup(deck(), deck())
			if err != nil {
				continue // a pair the guard refuses
			}
			tablesMu.Lock()
			other := takeGuardPrep(new(kop.Table))
			pp := takeGuardPrep(tbl)
			again := takeGuardPrep(tbl)
			tablesMu.Unlock()
			if other != nil || again != nil {
				t.Fatal("the prep was given out for another table, or twice")
			}
			if pp == nil {
				if len(tbl.NameCards)+len(tbl.NameCardsAny) == 0 {
					t.Fatal("no prep was kept for the table just built")
				}
				continue
			}
			taken++
			fresh := prepare(tbl)
			if pp.t != tbl || !reflect.DeepEqual(pp, fresh) {
				t.Fatalf("%s: the guard's prep differs from a fresh one", pool)
			}
		}
		t.Logf("%s: %d preps alike", pool, taken)
		if taken < 50 {
			t.Fatal("too few pairs")
		}
	}
}
