package search

import (
	"encoding/json"
	"os"
	"path/filepath"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestDealBiasOnDecks measures what the original dealer's truncation does on
// real decks (exp 249; a diagnostic, run with DEAL_DECKS=<glob of deck json>
// and DEAL_SET). Each deal takes a deck, shows its first k cards, draws a list
// from the others and deals the hidden cards. A list almost never holds every
// card already seen, so its residual is longer than the hidden slots in most
// deals; that is the overflow counter, and it is no fault by itself. What
// matters is which cards are then left out.
func TestDealBiasOnDecks(t *testing.T) {
	files, _ := filepath.Glob(os.Getenv("DEAL_DECKS"))
	if len(files) == 0 {
		t.Skip("DEAL_DECKS names no deck")
	}
	name := os.Getenv("DEAL_SET")
	if name == "" {
		name = "fdn"
	}
	set := cardsettest.Set(t, name)
	tbl, err := set.Pool()
	if err != nil {
		t.Fatal(err)
	}
	var decks [][]dirac.CardID
	for _, f := range files {
		var d struct{ Cards []cardset.Entry }
		raw, err := os.ReadFile(f)
		if err == nil {
			err = json.Unmarshal(raw, &d)
		}
		if err != nil {
			t.Fatal(err)
		}
		var ids []dirac.CardID
		for _, e := range d.Cards {
			i, ok := set.Lookup(e.Name)
			if !ok {
				t.Fatalf("%s: %s is not in %s", f, e.Name, name)
			}
			for range e.Count {
				ids = append(ids, dirac.CardID(i))
			}
		}
		decks = append(decks, ids)
	}
	b := NewBelief(tbl, decks)
	for _, unbiased := range []bool{false, true} {
		r := dirac.NewRand(249, 1)
		type tally struct{ dealt, want float64 }
		cards := map[dirac.CardID]*tally{}
		var third [3]tally
		deals, over, dropped := 0, 0, 0
		for rep := 0; rep < 200000; rep++ {
			real := append([]dirac.CardID(nil), decks[r.IntN(len(decks))]...)
			r.ShuffleCards(real)
			k := 1 + r.IntN(20)
			seen := append([]dirac.CardID(nil), real[:k]...)
			slices.Sort(seen)
			var mask uint8
			for _, c := range seen {
				mask |= CardColours(tbl, c)
			}
			probe := r // the list this deal draws
			var l []dirac.CardID
			if c := b.cover[mask&0x1f]; len(c) > 0 {
				l = b.decks[c[probe.IntN(len(c))]]
			} else {
				l = b.decks[probe.IntN(len(b.decks))]
			}
			out := make([]dirac.CardID, len(real)-k)
			_, ov := b.deal(&r, seen, mask, len(out), out, unbiased)
			deals++
			if !ov {
				continue
			}
			over++
			res := make([]dirac.CardID, len(l))
			n := residual(l, seen, res)
			dropped += n - len(out)
			p := float64(len(out)) / float64(n)
			for i, c := range res[:n] {
				if cards[c] == nil {
					cards[c] = &tally{}
				}
				cards[c].want += p
				third[3*i/n].want += p
			}
			pos := map[dirac.CardID][]int{}
			for i, c := range res[:n] {
				pos[c] = append(pos[c], i)
			}
			for _, c := range out {
				cards[c].dealt++
				third[3*pos[c][0]/n].dealt++
				if len(pos[c]) > 1 {
					pos[c] = pos[c][1:]
				}
			}
		}
		t.Logf("%s unbiased %v: %d deals, %.1f%% overflow, %.1f cards left out per overflowing deal", name, unbiased, deals, 100*float64(over)/float64(deals), float64(dropped)/float64(over))
		for i, x := range third {
			t.Logf("  list third %d by card id: dealt %.3f of the fair rate", i+1, x.dealt/x.want)
		}
		worst, none := 2.0, 0
		for c, x := range cards {
			if x.want < 200 {
				continue
			}
			worst = min(worst, x.dealt/x.want)
			if x.dealt < 0.5*x.want {
				none++
			}
			if tbl.Cards[c].Types&kop.TBasic != 0 {
				t.Logf("  %s: %.3f of the fair rate", tbl.CardName(c), x.dealt/x.want)
			}
		}
		t.Logf("  %d cards dealt under half the fair rate; lowest %.3f", none, worst)
		if unbiased && worst < 0.8 {
			t.Errorf("the unbiased dealer leaves a card at %.3f of its fair rate", worst)
		}
	}
}
