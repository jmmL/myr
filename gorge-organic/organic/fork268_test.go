package organic

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"testing"
)

// forkRun plays deals as a fork screen (both models a7 in Go, small play-out searches on both) and returns the ends,
// stats, and the log's decision and game records.
func forkRun(t *testing.T, deals []Deal, edit func(*Config)) (map[int]lookEnd, Stats, []ForkRec, []ForkGame) {
	t.Helper()
	log := filepath.Join(t.TempDir(), "fork.jsonl")
	ends, st := runLook(t, deals, 2, 4, func(c *Config) {
		c.ForkLog, c.ForkP, c.ForkReps = log, 1, 1
		if edit != nil {
			edit(c)
		}
	})
	var recs []ForkRec
	var games []ForkGame
	f, err := os.Open(log)
	if err != nil {
		if os.IsNotExist(err) {
			return ends, st, nil, nil
		}
		t.Fatal(err)
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<24)
	for sc.Scan() {
		var probe struct {
			End bool `json:"end"`
		}
		if err := json.Unmarshal(sc.Bytes(), &probe); err != nil {
			t.Fatal(err)
		}
		if probe.End {
			var g ForkGame
			json.Unmarshal(sc.Bytes(), &g)
			games = append(games, g)
			continue
		}
		var r ForkRec
		json.Unmarshal(sc.Bytes(), &r)
		recs = append(recs, r)
	}
	return ends, st, recs, games
}

func TestForkConfigChecks(t *testing.T) {
	bad := []Config{
		{ForkLog: "x", Search: true, Opp: OppSelf, GoNet: []string{"a"}},
		{ForkLog: "x", Search: true, Opp: OppSelf, GoNet: []string{"a", "b"}, ForkP: 1.5},
		{ForkLog: "x", Search: true, Opp: OppSelf, GoNet: []string{"a", "b"}, ForkKinds: []string{"attack"}},
		{ForkLog: "x", Search: true, Opp: OppSelf, GoNet: []string{"a", "b"}, ForkFinishLookTau: 0.03},
		{ForkLog: "x", Search: false, Opp: OppSelf, GoNet: []string{"a", "b"}},
	}
	for k, c := range bad {
		if checkFork(&c) == nil {
			t.Fatalf("config %d accepted", k)
		}
	}
	ok := Config{ForkLog: "x", Search: true, Opp: OppSelf, GoNet: []string{"a", "b"}, ForkKinds: []string{"attackers",
		"mulligan"}, ForkFinishLookTau: 0.03, OppBelief: 10, ForkFinishLookRule: map[string]float64{"priority": 0.95}}
	if err := checkFork(&ok); err != nil {
		t.Fatal(err)
	}
}

// TestFork268 (exp 268): the fork screen leaves the source games (model 1 on both seats) exactly as they are without
// forks; a candidate with model 1's own settings picks model 1's move at every sampled decision (same worlds, same
// draws), so it never forks; the fresh-world control does differ sometimes and its forks finish in {0, 0.5, 1}; every
// source game logs its end with eligible >= sampled decisions; a different candidate (model 0 with look-ahead
// imagined games) does differ, and 209's look-ahead finish player runs.
func TestFork268(t *testing.T) {
	look202Skip(t)
	deals := lookDeals(1, 26800)
	none, st0, recs0, games0 := forkRun(t, deals, func(c *Config) { c.ForkP = 1e-12 })
	same, st1, recs, games := forkRun(t, deals, nil)
	if fmt.Sprint(none) != fmt.Sprint(same) {
		t.Fatalf("the forks changed the source games:\n%v\n%v", none, same)
	}
	if st0.PoDecisions != st1.PoDecisions || st0.PoPlayouts != st1.PoPlayouts || st0.PoEvals != st1.PoEvals {
		t.Fatalf("the forks changed the source searches: %d/%d/%d vs %d/%d/%d", st0.PoDecisions, st0.PoPlayouts,
			st0.PoEvals, st1.PoDecisions, st1.PoPlayouts, st1.PoEvals)
	}
	if len(recs0) != 0 || len(games0) != len(deals) || len(games) != len(deals) || len(recs) == 0 {
		t.Fatalf("records %d / %d, games %d / %d", len(recs0), len(recs), len(games0), len(games))
	}
	var elig, sampled, ctrlDiff, fins int
	for _, g := range games {
		for s := 0; s < 2; s++ {
			elig += g.Elig[s]
			sampled += g.Sampled[s]
		}
	}
	for _, r := range recs {
		if r.Cand != r.Src {
			t.Fatalf("a candidate with model 1's settings chose otherwise: %+v", r)
		}
		if r.Ctrl != r.Src {
			ctrlDiff++
			if len(r.Fin) != 2 {
				t.Fatalf("control fork without two finishes: %+v", r)
			}
		}
		for _, w := range r.Fin {
			for _, x := range w {
				fins++
				if x != 0 && x != 0.5 && x != 1 {
					t.Fatalf("finish result %v", x)
				}
			}
		}
	}
	if sampled != len(recs) || elig != sampled || int64(ctrlDiff) != st1.ForkCtrlDiff || st1.ForkDiff != 0 ||
		int64(fins) != st1.ForkFins || ctrlDiff == 0 {
		t.Fatalf("eligible %d sampled %d records %d, control differs %d (%d), candidate differs %d, finishes %d (%d)",
			elig, sampled, len(recs), ctrlDiff, st1.ForkCtrlDiff, st1.ForkDiff, fins, st1.ForkFins)
	}
	t.Logf("%d sampled decisions in %d games, control differs %d", len(recs), len(games), ctrlDiff)

	// a different candidate and the look-ahead finish player; only combat decisions sampled
	_, st2, recs2, _ := forkRun(t, deals, func(c *Config) {
		c.PlayoutLookTau, c.PlayoutLookK = []float64{0.03, 0}, 1
		c.ForkNoControl, c.ForkFinishLookTau, c.ForkFinishLookRule = true, 0.03, map[string]float64{"*": 0.95}
		c.ForkP = 0.5
	})
	var diff int
	for _, r := range recs2 {
		if r.Ctrl != -1 {
			t.Fatal("control ran with fork_no_control")
		}
		if r.Cand != r.Src {
			diff++
		}
	}
	if diff == 0 || int64(diff) != st2.ForkDiff || len(recs2) == 0 {
		t.Fatalf("look candidate: %d records, %d differ (%d)", len(recs2), diff, st2.ForkDiff)
	}
	t.Logf("look candidate: %d sampled, %d differ", len(recs2), diff)
}
