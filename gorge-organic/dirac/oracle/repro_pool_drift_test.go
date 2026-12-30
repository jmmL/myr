package oracle

import (
	"slices"
	"sort"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
)

// reproPoolDrift is the cards of r's decks its recorded synthetic pool no
// longer holds, sorted. Bucket membership of the tail pools is a function of the
// whole lowered-name list, so a lowering that changes its length moves one card
// per bucket boundary after the insertion point: a recording whose deck
// straddled the boundary is then dealt from a table of its own (reproSet). Pool names outside the synthetic namespaces
// (custom, standard-meta, one-off) are built from the recording itself and
// cannot drift.
func reproPoolDrift(t *testing.T, pool string, r *Repro) []string {
	t.Helper()
	set := cardsettest.Synth(t, pool)
	seen := map[string]bool{}
	var missing []string
	for _, d := range r.Cards {
		for _, n := range d {
			if seen[n] {
				continue
			}
			seen[n] = true
			if _, ok := set.Lookup(n); !ok {
				missing = append(missing, n)
			}
		}
	}
	sort.Strings(missing)
	return missing
}

// synthPoolName reports whether pool is a synthetic pool's name: its prefix is
// one of the synthetic namespaces and a table of it exists (the retired dr-mbc
// splits have recordings but no table, and no test replays them).
func synthPoolName(pool string, tables map[string]bool) bool {
	for _, p := range []string{"tail-", "std-", "dr-"} {
		if strings.HasPrefix(pool, p) {
			return tables[pool]
		}
	}
	return false
}

// TestReproDecksAreInTheirRecordedPool requires every recording on a synthetic
// pool to find each of its deck cards in that pool or, when the card has moved
// to another list since, in some other synthetic pool: reproSet then plays the
// recording on a table of its own two decks, the same game. A card in no pool is
// one the generator stopped lowering, and the recording can no longer be dealt.
func TestReproDecksAreInTheirRecordedPool(t *testing.T) {
	t.Parallel()
	names := cardsettest.SynthNames(t)
	tables := map[string]bool{}
	for _, n := range names {
		tables[n] = true
	}
	// held caches whether any synthetic pool holds a card.
	held := map[string]bool{}
	inAnyPool := func(card string) bool {
		ok, seen := held[card]
		if !seen {
			ok = slices.ContainsFunc(names, func(p string) bool {
				_, in := cardsettest.Synth(t, p).Lookup(card)
				return in
			})
			held[card] = ok
		}
		return ok
	}
	checked, moved := 0, 0
	for _, path := range reproFiles(t) {
		r, err := ReadRepro(path)
		if err != nil {
			t.Fatalf("%s: %v", path, err)
		}
		if !synthPoolName(r.Pool, tables) {
			continue
		}
		checked++
		miss := reproPoolDrift(t, r.Pool, r)
		if len(miss) > 0 {
			moved++
		}
		for _, n := range miss {
			if !inAnyPool(n) {
				t.Errorf("%s: no synthetic pool holds %q any more: the recording cannot be dealt", reproName(path), n)
			}
		}
	}
	if checked == 0 {
		t.Fatal("no recording names a synthetic pool")
	}
	t.Logf("%d recordings on synthetic pools, %d of them played on their own decks' table", checked, moved)
}
