package organic

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"testing"
)

// clearWall zeroes the wall-clock times, and the one sum of fractions: which slot gets which deal varies, and with
// it the order of the sum, so two equal runs can differ in its last bits. What it sums (each decision's Q) the callers
// compare exactly.
func clearWall(st *Stats) {
	st.PoQSpread = 0
	st.PoNanos, st.PoSeatNanos, st.PoSeatMaxNanos = 0, [2]int64{}, [2]int64{}
	st.PoMsHist, st.PoSeatMsHist = [200]int64{}, [2][200]int64{}
	st.LookNanos, st.Pc142HashNs, st.Pc142CmpNs, st.Pc142FwdNs, st.Lc251FwdNs = 0, 0, 0, 0, 0
}

// clearWorkers also zeroes what depends on which worker ran which imagined game: every worker has caches and batches of
// its own.
func clearWorkers(st *Stats) {
	clearWall(st)
	st.Pc142Hits, st.Pc142Fwd, st.Pc142Stored, st.Pc142Full, st.Pc142Bytes = [2]int64{}, 0, 0, 0, 0
	st.Lc251Hits, st.Lc251Fwd, st.Lc251Full, st.Lc251Bytes, st.B252Calls, st.B252Rows = 0, 0, 0, 0, 0, 0
}

func readSlow(t *testing.T, path string) []slowMove {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var out []slowMove
	for _, ln := range bytes.Split(bytes.TrimSpace(raw), []byte("\n")) {
		var m slowMove
		if err := json.Unmarshal(ln, &m); err != nil {
			t.Fatalf("%v: %s", err, ln)
		}
		out = append(out, m)
	}
	return out
}

// TestSlowLog297 (exp 297): the slow-move record changes no game, search or counter, with one worker and with four, one
// row at a time and batched, caches and looks on; its lines cover every searched move and add up to the Env's counters;
// a threshold leaves the fast moves out.
func TestSlowLog297(t *testing.T) {
	look202Skip(t)
	defer withImpl(t, GoNetCLoop)()
	defer SetProf254(false)
	for _, tc := range []struct {
		name  string
		deals []Deal
		edit  func(*Config)
	}{
		{"one worker", lookDeals(2, 29701), func(c *Config) { c.PlayoutWorkers, c.GoThreads = 1, 1 }},
		{"four workers, stop rule, batched, caches, look", lookDeals(1, 29703), func(c *Config) {
			c.PlayoutWorkers, c.PlayoutBatch, c.PlayoutCacheMB, c.LookCacheMB = 4, true, 4, 4
			c.PlayoutLookTau, c.Playout, c.OppPlayout, c.PlayoutStopZ, c.PlayoutStopEq = []float64{0.03, 0.03}, 6, 6, 2, 0.005
			c.OppPlayoutStopZ, c.OppPlayoutStopEq = 2, 0.005
			c.PlayoutStopStep, c.PlayoutFairShare, c.LookExt = 2, 1, []bool{true, false} // and the members of 297
		}},
	} {
		SetProf254(false)
		off, s0 := runLook(t, tc.deals, 2, 16, tc.edit)
		path := filepath.Join(t.TempDir(), "slow.jsonl")
		on, s1 := runLook(t, tc.deals, 2, 16, func(c *Config) { tc.edit(c); c.SlowLog, c.SlowGames = path, true })
		hist, cacheHits := s1.PoSeatMsHist, s1.Pc142Hits[0]+s1.Pc142Hits[1]
		clearWorkers(&s0)
		clearWorkers(&s1)
		if fmt.Sprint(off) != fmt.Sprint(on) || s0 != s1 {
			t.Fatalf("%s: the log changed the games:\n%v\n%v\n%+v\n%+v", tc.name, off, on, s0, s1)
		}
		ms := readSlow(t, path)
		if int64(len(ms)) != s1.PoDecisions || len(ms) == 0 {
			t.Fatalf("%s: %d lines for %d searched moves", tc.name, len(ms), s1.PoDecisions)
		}
		var plays, evals, looks, lookMoves, hits int64
		var seats, binned [2]int64
		ends, stops := map[string]int{}, map[string]int{}
		for i, m := range ms {
			plays += m.Playouts
			evals += m.Decisions
			looks += m.Looks
			lookMoves += m.LookMoves
			hits += m.CacheHit
			seats[m.Model]++
			stops[m.Stop]++
			jobs := 0
			var busy, cpu float64
			for _, r := range m.Rounds {
				jobs += r.Jobs
				busy += r.Busy
				cpu += r.CPU
				if r.Slow > r.Wall || r.Busy > r.Wall*float64(m.Workers) {
					t.Fatalf("%s line %d: round times %+v", tc.name, i, r)
				}
			}
			if jobs != len(m.Imagined) || int64(jobs) != m.Playouts || busy <= 0 || cpu <= 0 || busy > m.Ms*float64(m.Workers) {
				t.Fatalf("%s line %d: %d jobs, %d entries, %d play-outs, busy %.3f, cpu %.3f, ms %.3f", tc.name, i, jobs,
					len(m.Imagined), m.Playouts, busy, cpu, m.Ms)
			}
			if p := m.Playout; m.NetEvals > m.CacheHit && (p.Encode <= 0 || p.Net <= 0) || p.Deal+p.Engine+p.Encode+p.Net+m.LookMs > busy {
				t.Fatalf("%s line %d: split %+v, looks %.3f, busy %.3f", tc.name, i, p, m.LookMs, busy)
			}
			if l := m.Look; m.Looks > 0 && (m.LookEvals > 0 && l.Encode <= 0 || l.Deal+l.Engine+l.Encode+l.Net > m.LookMs) {
				t.Fatalf("%s line %d: look split %+v of %.3f", tc.name, i, l, m.LookMs)
			}
			var decs, sumNs, lookNs int64
			sum := make([]float64, m.Cands)
			n := make([]int, m.Cands)
			for _, g := range m.Imagined {
				ends[g.End]++
				decs += int64(g.Decs)
				sumNs += g.Ns
				lookNs += g.LookNs
				if g.V >= 0 {
					sum[g.C] += g.V
					n[g.C]++
				}
				if g.LookNs+g.NetNs > g.Ns {
					t.Fatalf("%s line %d: entry %+v", tc.name, i, g)
				}
			}
			if decs != m.Decisions || float64(sumNs)/1e6 > busy || float64(lookNs)/1e6 > m.LookMs+1e-6 {
				t.Fatalf("%s line %d: entries hold %d of %d decisions, %.3f of %.3f ms", tc.name, i, decs, m.Decisions,
					float64(sumNs)/1e6, busy)
			}
			for c := range sum {
				if n[c] != m.N[c] || n[c] > 0 && sum[c]/float64(n[c]) != m.Q[c] {
					t.Fatalf("%s line %d: candidate %d: entries %v / %d, line %v / %d", tc.name, i, c, sum[c], n[c], m.Q[c], m.N[c])
				}
			}
			if m.Best == m.Second || m.Options < m.Encoded || m.Encoded < m.Cands || m.Hand[0] > 20 {
				t.Fatalf("%s line %d: %+v", tc.name, i, m)
			}
		}
		for k := range hist {
			for _, x := range hist[k] {
				binned[k] += x
			}
		}
		if plays != s1.PoPlayouts || evals != s1.PoEvals || looks != s1.LookDec || lookMoves != s1.Ext247Greedy || hits != cacheHits ||
			seats != s1.PoSeatDecisions || binned != seats || ends[""] > 0 {
			t.Fatalf("%s: play-outs %d/%d, decisions %d/%d, looks %d/%d, seats %v/%v/%v, ends %v", tc.name, plays,
				s1.PoPlayouts, evals, s1.PoEvals, looks, s1.LookDec, seats, binned, s1.PoSeatDecisions, ends)
		}
		t.Logf("%s: %d moves, ends %v, stops %v", tc.name, len(ms), ends, stops)

		few := filepath.Join(t.TempDir(), "few.jsonl")
		runLook(t, tc.deals, 2, 16, func(c *Config) { tc.edit(c); c.SlowLog, c.SlowMs = few, 1e7 })
		if raw, err := os.ReadFile(few); err != nil || len(raw) != 0 {
			t.Fatalf("%s: a move of 10,000 s? %v %q", tc.name, err, raw)
		}
	}
	if checkSlow(&Config{Playout: 8, SlowLog: filepath.Join(t.TempDir(), "x"), ForkLog: "y"}) == nil {
		t.Fatal("slow_log with fork_log must be refused")
	}
}
