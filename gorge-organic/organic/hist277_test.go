package organic

import (
	"bufio"
	"encoding/json"
	"math/rand"
	"os"
	"path/filepath"
	"reflect"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// TestHist277: the history log leaves play unchanged, writes rows with labels in {0, 1} and priors in [0, 1], and its
// features are unchanged when the opponent's hidden cards (hand and library) are re-dealt.
func TestHist277(t *testing.T) {
	deals := lookDeals(2, 27701)
	endsOff, stOff := runLook(t, deals, 2, 4, nil)
	var scratch dirac.State
	swaps, diffs, labelMoves := 0, 0, 0
	rng := rand.New(rand.NewSource(1))
	histSwapProbe = func(sl *slot, me uint8, snap, hist map[string]float64) {
		op := 1 - me
		scratch.CopyFrom(&sl.s)
		var buf [2 * dirac.MaxDeck]dirac.CardID
		n := scratch.HiddenCards(op, buf[:])
		cards := append([]dirac.CardID(nil), buf[:n]...)
		rng.Shuffle(len(cards), func(i, j int) { cards[i], cards[j] = cards[j], cards[i] })
		scratch.DealHiddenOrdered(op, cards)
		snap2, hist2, ou := sl.hist277.features(&scratch, &sl.d, me)
		swaps++
		if !reflect.DeepEqual(snap, snap2) || !reflect.DeepEqual(hist, hist2) {
			diffs++
		}
		if !reflect.DeepEqual(histLabels(&scratch, op, ou), histLabels(&sl.s, op, ou)) {
			labelMoves++
		}
	}
	defer func() { histSwapProbe = nil }()
	log := filepath.Join(t.TempDir(), "hist.jsonl")
	endsOn, stOn := runLook(t, deals, 2, 4, func(c *Config) { c.HistLog, c.HistP, c.HistTurns = log, 1, []int{1, 30} })
	if !reflect.DeepEqual(endsOff, endsOn) || stOff.Decisions != stOn.Decisions || stOff.PoDecisions != stOn.PoDecisions {
		t.Fatalf("the history log changed play: %v vs %v (%d/%d decisions)", endsOff, endsOn, stOff.Decisions, stOn.Decisions)
	}
	f, err := os.Open(log)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<24)
	rows, inst, cast := 0, 0, 0
	for sc.Scan() {
		var r HistRec
		if err := json.Unmarshal(sc.Bytes(), &r); err != nil {
			t.Fatal(err)
		}
		rows++
		for k, v := range r.Label {
			if v != 0 && v != 1 {
				t.Fatalf("label %s = %v", k, v)
			}
		}
		for k, v := range r.Prior {
			if v < 0 || v > 1 {
				t.Fatalf("prior %s = %v", k, v)
			}
		}
		if r.Label["castable"] > r.Label["instant"] {
			t.Fatal("castable without instant")
		}
		inst += int(r.Label["instant"])
		cast += int(r.Label["castable"])
	}
	if rows == 0 || int64(rows) != stOn.HistRows {
		t.Fatalf("rows %d, HistRows %d", rows, stOn.HistRows)
	}
	if diffs != 0 {
		t.Fatalf("history or snapshot features changed under %d of %d hidden re-deals", diffs, swaps)
	}
	t.Logf("hist: %d rows, instant %d, castable %d; %d hidden re-deals left features unchanged (labels moved %d)",
		rows, inst, cast, swaps, labelMoves)
}
