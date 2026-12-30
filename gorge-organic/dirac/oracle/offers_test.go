package oracle

import (
	"bytes"
	"strings"
	"testing"
)

// TestOfferCountersInGame plays one seeded lockstep game over the
// kevidenceDecks fixture with WithCoverage and expects (exp 281): every cast
// card's "cast" key offered at least once; no key chosen more often than it
// was offered (an elided or posed decision counts its options before the one
// applied); a card's owed keys listed in the offer TSV; and the TSV's five
// columns.
func TestOfferCountersInGame(t *testing.T) {
	const seed = 3
	reg, set, gd := lockstepPool(t, "evidence", kevidenceDecks)
	tbl, _, _, err := set.Matchup(kevidenceDecks[0], kevidenceDecks[1])
	if err != nil {
		t.Fatal(err)
	}
	m, err := NewMatchup(reg, [2]string{"evidence-a", "evidence-b"}, gd, 1)
	if err != nil {
		t.Fatal(err)
	}
	k, err := SetSide(set, tbl, Config{})(m, seed)
	if err != nil {
		t.Fatal(err)
	}
	defer CloseSide(k)
	var cov *Coverage
	res := Lockstep(m, seed, k, castFirstPolicy(seed), WithCoverage(RunConfig{MaxDecisions: 4000, MaxTurns: 40}, m, &cov))
	if !res.Clean() || cov == nil {
		t.Fatalf("seed %d: clean %v, coverage %v", seed, res.Clean(), cov)
	}
	offered, chosen := 0, 0
	for n, cc := range cov.Cards {
		if cc.OfferKeys == nil {
			t.Errorf("%s: no owed offer keys recorded", n)
		}
		for key, c := range cc.Chosen {
			if c > cc.Offered[key] {
				t.Errorf("%s %s: chosen %d > offered %d", n, key, c, cc.Offered[key])
			}
			chosen += c
		}
		for _, c := range cc.Offered {
			offered += c
		}
		if cc.Cast > 0 && cc.Offered["cast"] == 0 && cc.Offered["cast/kicked"] == 0 {
			t.Errorf("%s: cast %d times but its cast was never counted offered (%v)", n, cc.Cast, cc.Offered)
		}
	}
	if offered == 0 || chosen == 0 {
		t.Fatalf("offered %d, chosen %d: the counters saw nothing", offered, chosen)
	}
	var w bytes.Buffer
	if err := cov.WriteOfferTSV(&w); err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(w.String(), "card\tkey\toffered\tchosen\towed\n") {
		t.Fatalf("offer TSV header: %q", strings.SplitN(w.String(), "\n", 2)[0])
	}
	for _, line := range strings.Split(strings.TrimSuffix(w.String(), "\n"), "\n") {
		if n := strings.Count(line, "\t"); n != 4 {
			t.Fatalf("offer TSV row has %d tabs, want 4: %q", n, line)
		}
	}
	t.Logf("offered %d, chosen %d, never offered %d: %v", offered, chosen, len(cov.NeverOffered()), cov.NeverOffered())
}
