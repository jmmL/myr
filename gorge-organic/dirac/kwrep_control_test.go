package dirac

import (
	"math/bits"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
	v "github.com/adams-shaun/gorge/dirac/vanilla"
)

// TestControlKeywordRepeats: each live control record grants its AddKWs$
// keyword once, so two Involuntary Employments on the same creature list
// haste twice (FDN pair 60288). FeatGrantedRep unioned the control records'
// haste into one bit, so the second listing went missing from the feat
// encoding's sparse bag.
func TestControlKeywordRepeats(t *testing.T) {
	sc := newScen(t, Config{})
	o := sc.perm(v.Plains, 0)
	sl := sc.slot(o)
	for i := 0; i < 2; i++ {
		if !sc.s.gainControl(sl, 1, 1, kop.DurEOT, NoObj, 0, false) {
			t.Fatal("gainControl refused a control record")
		}
		// OpGainControlEOT / gainControlOne's AddKWs$ rider
		sc.s.g.fx[sc.s.g.nfx-1].r.fl |= fcHaste
	}
	if got := sc.s.FeatCtrlKw(o); got&kop.KwHaste == 0 {
		t.Fatalf("precondition: control records grant %#x, want Haste", got)
	}
	g, rep, _ := sc.s.FeatGrantedRep(o)
	if g&kop.KwHaste == 0 {
		t.Fatalf("precondition: granted %#x lacks Haste", g)
	}
	b := bits.TrailingZeros32(uint32(kop.KwHaste))
	if got := int(rep[b]) + 1; got != 2 {
		t.Fatalf("haste listed %d times, want 2 (one per control record)", got)
	}
}

// TestControlHasteOlderThanLoss: the haste a steal gives is listed only while
// no newer effect has taken all the creature's abilities (CR 613.1f, 613.7).
// Depth Defiler, stolen by Infernal Captor and then enchanted by Trickster's
// Elk, kept it (MH3 rehearsal round 5, pair 3888).
func TestControlHasteOlderThanLoss(t *testing.T) {
	deck := []cardset.Entry{{Name: "Witness Protection", Count: 1}, {Name: "Ambush Wolf", Count: 1}, {Name: "Plains", Count: 10}}
	set := cardsettest.Set(t, "fdn")
	tbl, da, _, err := set.Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for _, c := range da {
		id[tbl.Cards[c].Name] = c
	}
	hashes := map[string]uint64{}
	for _, tc := range []struct {
		order string // s: a steal with haste; a: an Aura taking all abilities
		want  int    // how many times haste is listed
	}{{"s", 1}, {"sa", 0}, {"as", 1}, {"sas", 1}, {"ssa", 0}, {"asa", 0}, {"aas", 1}, {"asas", 1}, {"aass", 2}} {
		sc := newScenTable(t, tbl, Config{NoElide: true})
		wolf := sc.perm(id["Ambush Wolf"], 0)
		sl := sc.slot(wolf)
		for _, step := range tc.order {
			if step == 'a' {
				sc.s.attachTo(sc.k, sc.slot(sc.perm(id["Witness Protection"], 0)), sl)
				continue
			}
			if !sc.s.gainControl(sl, 0, 0, kop.DurEOT, NoObj, 0, false) {
				t.Fatal("gainControl refused a control record")
			}
			sc.s.g.fx[sc.s.g.nfx-1].r.fl |= fcHaste
		}
		if got := sc.s.kw(sc.k, sl)&kop.KwHaste != 0; got != (tc.want > 0) {
			t.Errorf("%s: haste %v, want %v", tc.order, got, tc.want > 0)
		}
		g, rep, _ := sc.s.FeatGrantedRep(wolf)
		n := 0
		if g&kop.KwHaste != 0 {
			n = 1 + int(rep[bits.TrailingZeros32(uint32(kop.KwHaste))])
		}
		if n != tc.want {
			t.Errorf("%s: haste listed %d times, want %d", tc.order, n, tc.want)
		}
		hashes[tc.order] = sc.s.ViewHash(0, nil)
	}
	if hashes["sa"] == hashes["as"] {
		t.Error("a creature with the haste and one that lost it share a ViewHash")
	}
}

// TestCounterKeywordOlderThanLoss: the keyword a counter gives is listed only
// while no newer effect has taken all the creature's abilities (CR 613.1f,
// 613.7): a creature with a flying counter that is then enchanted by an Aura
// taking its abilities can't fly, and one that gets the counter later can.
func TestCounterKeywordOlderThanLoss(t *testing.T) {
	deck := []cardset.Entry{{Name: "Witness Protection", Count: 1}, {Name: "Ambush Wolf", Count: 1}, {Name: "Plains", Count: 10}}
	set := cardsettest.Set(t, "fdn")
	tbl, da, _, err := set.Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for _, c := range da {
		id[tbl.Cards[c].Name] = c
	}
	hashes := map[string]uint64{}
	for _, tc := range []struct {
		order string // c: a flying counter; a: an Aura taking all abilities
		flies bool
	}{{"c", true}, {"ca", false}, {"ac", true}} {
		sc := newScenTable(t, tbl, Config{NoElide: true})
		wolf := sc.perm(id["Ambush Wolf"], 0)
		sl := sc.slot(wolf)
		for _, step := range tc.order {
			if step == 'a' {
				sc.s.attachTo(sc.k, sc.slot(sc.perm(id["Witness Protection"], 0)), sl)
			} else {
				sc.s.placeCounters(sc.k, sl, int(kop.CtrFlying), 1, 0, ctrPutEffect)
			}
		}
		if got := sc.s.kw(sc.k, sl)&kop.KwFlying != 0; got != tc.flies {
			t.Errorf("%s: flying %v, want %v", tc.order, got, tc.flies)
		}
		g, _, _ := sc.s.FeatGrantedRep(wolf)
		if got := g&kop.KwFlying != 0; got != tc.flies {
			t.Errorf("%s: flying listed %v, want %v", tc.order, got, tc.flies)
		}
		hashes[tc.order] = sc.s.ViewHash(0, nil)
		if tc.order == "ca" {
			DebugFeatLostKw = true
			g, _, _ = sc.s.FeatGrantedRep(wolf)
			DebugFeatLostKw = false
			if g&kop.KwFlying == 0 {
				t.Error("the mutation does not bring the fault back")
			}
		}
	}
	if hashes["ca"] == hashes["ac"] {
		t.Error("a creature that flies and one that lost it share a ViewHash")
	}
}
