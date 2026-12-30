package organic

import (
	"fmt"
	"os"
	"path/filepath"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

func TestBeliefPick248(t *testing.T) {
	sets := []beliefSet{
		{names: map[string]bool{"Plains": true, "Island": true}},
		{names: map[string]bool{"Plains": true, "Island": true, "Ajani's Pridemate": true}},
		{names: map[string]bool{"Plains": true}},
	}
	deck := []cardset.Entry{{Name: "Plains", Count: 8}, {Name: "Ajani's Pridemate", Count: 2}}
	if k := beliefPick(sets, deck); k != 1 {
		t.Fatalf("picked %d, want 1", k)
	}
	if k := beliefPick(sets, []cardset.Entry{{Name: "Plains", Count: 8}}); k != 0 {
		t.Fatalf("tie picked %d, want the earlier set 0", k)
	}
}

// lands248 writes a pool of one deck of 40 basic lands (a "set" whose cards cover only an FDN deck's lands).
func lands248(t *testing.T) string {
	dir := t.TempDir()
	if err := os.MkdirAll(filepath.Join(dir, "decks"), 0o755); err != nil {
		t.Fatal(err)
	}
	deck := `{"name": "lands", "format": "limited", "cards": [{"name": "Plains", "count": 20}, {"name": "Swamp", "count": 20}]}`
	os.WriteFile(filepath.Join(dir, "decks", "lands.json"), []byte(deck), 0o644)
	os.WriteFile(filepath.Join(dir, "pool.tsv"), []byte("deck\tsplit\tcolors\tmain_colors\tcards\nlands\ttrain\tWB\tWB\t40\n"), 0o644)
	return filepath.Join(dir, "pool.tsv")
}

// TestBeliefSets248 (exp 248): with per-set closed lists every FDN matchup deals from the FDN pool whatever the order
// of the pools (the lands-only pool covers only their basic lands), both lists load, opp_belief_pool beside them is
// refused, and searched games play to their ends on them.
func TestBeliefSets248(t *testing.T) {
	look202Skip(t)
	lands := lands248(t)
	for _, order := range [][]string{{lands, look202Pool}, {look202Pool, lands}} {
		cfg := Config{Decks: sampleDecks(t, 4), Batch: 1, Opp: OppSelf, Search: true, GoNet: []string{look202Net, look202Net},
			OppBelief: 300, OppBeliefPools: order, Workers: 1, Mulligans: 2}
		e, _ := newTestEnv(t, cfg)
		if len(e.beliefSets) != 2 {
			t.Fatalf("%d belief sets", len(e.beliefSets))
		}
		fdn := 0
		if order[0] == lands {
			fdn = 1
		}
		if n := len(e.beliefSets[fdn].decks); n != 300 {
			t.Fatalf("FDN pool loaded %d decks", n)
		}
		for a := range e.decks {
			for b := range e.decks {
				got := e.beliefFor([2]int{a, b})
				if &got[0] != &e.beliefSets[fdn].decks[0] {
					t.Fatalf("matchup %d-%d deals from the wrong pool (order %v)", a, b, order)
				}
			}
		}
	}
	bad := Config{Decks: sampleDecks(t, 2), Batch: 1, OppBelief: 10, OppBeliefPools: []string{lands}, OppBeliefPool: look202Pool}
	if _, err := New(bad); err == nil {
		t.Fatal("opp_belief_pool beside opp_belief_pools accepted")
	}
	deals := lookDeals(2, 24800)
	ends, st := runLook(t, deals, 2, 4, func(c *Config) {
		c.OppBeliefPool, c.OppBeliefPools = "", []string{lands, look202Pool}
		c.OppPlayout = 0
	})
	if len(ends) != len(deals) || st.PoDecisions == 0 {
		t.Fatalf("ends %d, searched decisions %d", len(ends), st.PoDecisions)
	}
	t.Log(fmt.Sprintf("searched games on per-set lists: %v, %d searched decisions", ends, st.PoDecisions))
}
