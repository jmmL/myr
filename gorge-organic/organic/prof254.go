package organic

// Exp 254 counters (checks agreed 21 Dec for 261-263 and 265): what Go's profiler does not record, behind the same
// switch. ORGANIC_PPROF containing "counters" (or "all"/"1") turns them on for the process; off, every hook is one
// predictable branch on a package bool. The liborganic exports write Prof254Snapshot() as counters-<pid>.json next
// to the profiles.
//
//   - Imagined-game preparation, by phase (ns and count): copy_state (State.CopyFrom), deal_world (DealWorld),
//     rebuild_decision (StepInto after the deal), match_move, forced_steps (single-option steps up to the next real
//     decision), encode (encodeAt), for play-outs and the look separately (262: prepare a world once per decision).
//   - Bytes copied: State.CopyFrom bytes (CopySize) and the look's staging copies, against imagined decisions encoded
//     (bytes per imagined decision; 262's "extra copying may erase the saving").
//   - Network batches by call site (play-out batched, play-out one row, look batched, look one row): histograms of
//     rows per call weighted by calls, rows and forward ns, and separately the policy rows and value rows per call
//     (261: how many rows are ready per pass).
//   - Worker barriers (playout.each): per round, the summed busy time of the workers, the time each worker waits for
//     the slowest, the slowest worker's time, the round's wall time, and a histogram of slowest / mean.
//
// Each worker owns a shard (no shared cache lines on the hot path); a snapshot sums the shards. Counters are atomic
// so a snapshot taken mid-run (ORGANIC_PPROF_SEGMENT) is safe.

import (
	"os"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

// prof254On is read once, at load (the profiler's own switch is read then too).
var prof254On = prof254Wanted(os.Getenv("ORGANIC_PPROF"))

func prof254Wanted(spec string) bool {
	for _, p := range strings.Split(strings.ToLower(spec), ",") {
		switch strings.TrimSpace(p) {
		case "counters", "all", "1", "true", "on":
			return true
		}
	}
	return false
}

// Prof254On reports whether the counters are on (liborganic writes them only then).
func Prof254On() bool { return prof254On }

// SetProf254 turns the counters on or off (tests; liborganic's explicit org_pprof_start).
func SetProf254(on bool) { prof254On = on }

const (
	phCopy = iota
	phDeal
	phRebuild
	phMatch
	phForced
	phEncode
	phNum
)

var phNames = [phNum]string{"copy_state", "deal_world", "rebuild_decision", "match_move", "forced_steps", "encode"}

const (
	siteLook                                                    = 1 // phase table: 0 play-outs, 1 look
	sitePoBatch, sitePoOne, siteLookBatch, siteLookOne, siteNum = 0, 1, 2, 3, 4
)

var siteNames = [siteNum]string{"playout_batch", "playout_one", "look_batch", "look_one"}

// batch-size buckets: 1, 2, 3, 4, 5-8, 9-16, 17-32, 33-64, 65-128, 129+
var bucketNames = []string{"1", "2", "3", "4", "5-8", "9-16", "17-32", "33-64", "65-128", "129+"}

func bucket(n int) int {
	switch {
	case n <= 4:
		return max(n, 1) - 1
	case n <= 8:
		return 4
	case n <= 16:
		return 5
	case n <= 32:
		return 6
	case n <= 64:
		return 7
	case n <= 128:
		return 8
	}
	return 9
}

type p254Hist struct{ calls, rows, ns [10]atomic.Int64 }

func (h *p254Hist) add(n int, ns int64) {
	b := bucket(n)
	h.calls[b].Add(1)
	h.rows[b].Add(int64(n))
	h.ns[b].Add(ns)
}

// p254 is one worker's shard.
type p254 struct {
	phNs, phN         [2][phNum]atomic.Int64
	copyBytes, copies [2]atomic.Int64
	stageBytes        atomic.Int64
	decisions         [2]atomic.Int64 // imagined decisions encoded: play-outs, look
	hist              [siteNum]p254Hist
	kind              [siteNum][2]p254Hist // rows per call of each kind: policy (logits wanted), value only
	_                 [64]byte             // keep the next shard off this one's cache line
}

var p254Reg struct {
	sync.Mutex
	shards []*p254
}

// barrier counters: one round's join is on the caller's goroutine, but several searches can run at once
var p254Bar struct {
	rounds, workers, busyNs, waitNs, slowNs, wallNs atomic.Int64
	ratio                                           [6]atomic.Int64 // slowest / mean: <1.1, <1.25, <1.5, <2, <3, >=3
}

func newP254() *p254 {
	p := &p254{}
	p254Reg.Lock()
	p254Reg.shards = append(p254Reg.shards, p)
	p254Reg.Unlock()
	return p
}

// shard returns *pp, made on first use.
func shard254(pp **p254) *p254 {
	if *pp == nil {
		*pp = newP254()
	}
	return *pp
}

// t254 starts a phase timer (zero when off).
func t254() int64 {
	if !prof254On {
		return 0
	}
	return time.Now().UnixNano()
}

// ph adds the time since t0 to phase k of table site and returns now (the next phase's start).
func (p *p254) ph(site, k int, t0 int64) int64 {
	now := time.Now().UnixNano()
	p.phNs[site][k].Add(now - t0)
	p.phN[site][k].Add(1)
	return now
}

func (p *p254) copied(site, bytes int) {
	p.copyBytes[site].Add(int64(bytes))
	p.copies[site].Add(1)
}

// batch records one network call at site: n rows, of which pol ask for logits, in ns nanoseconds.
func (p *p254) batch(site, n, pol int, ns int64) {
	p.hist[site].add(n, ns)
	if pol > 0 {
		p.kind[site][0].add(pol, ns)
	}
	if n-pol > 0 {
		p.kind[site][1].add(n-pol, ns)
	}
}

// barrier254 records one join of workers whose busy times are ns, over wall nanoseconds.
func barrier254(ns []int64, wall int64) {
	if len(ns) < 2 {
		return
	}
	var sum, slow int64
	for _, x := range ns {
		sum += x
		slow = max(slow, x)
	}
	var wait int64
	for _, x := range ns {
		wait += slow - x
	}
	p254Bar.rounds.Add(1)
	p254Bar.workers.Add(int64(len(ns)))
	p254Bar.busyNs.Add(sum)
	p254Bar.waitNs.Add(wait)
	p254Bar.slowNs.Add(slow)
	p254Bar.wallNs.Add(wall)
	r := float64(slow) * float64(len(ns)) / float64(max(sum, 1))
	b := 5
	for i, lim := range []float64{1.1, 1.25, 1.5, 2, 3} {
		if r < lim {
			b = i
			break
		}
	}
	p254Bar.ratio[b].Add(1)
}

func histMap(h *p254Hist) map[string]any {
	calls, rows, ns := map[string]int64{}, map[string]int64{}, map[string]int64{}
	var tc, tr int64
	for b, name := range bucketNames {
		if c := h.calls[b].Load(); c > 0 {
			calls[name], rows[name], ns[name] = c, h.rows[b].Load(), h.ns[b].Load()
			tc += c
			tr += rows[name]
		}
	}
	out := map[string]any{"calls": calls, "rows": rows, "ns": ns, "total_calls": tc, "total_rows": tr}
	if tc > 0 {
		out["mean_rows"] = float64(tr) / float64(tc)
	}
	return out
}

// Prof254Snapshot sums every shard (safe while workers run).
func Prof254Snapshot() map[string]any {
	p254Reg.Lock()
	shards := append([]*p254(nil), p254Reg.shards...)
	p254Reg.Unlock()
	var sum p254
	for _, p := range shards {
		for s := range 2 {
			for k := range phNum {
				sum.phNs[s][k].Add(p.phNs[s][k].Load())
				sum.phN[s][k].Add(p.phN[s][k].Load())
			}
			sum.copyBytes[s].Add(p.copyBytes[s].Load())
			sum.copies[s].Add(p.copies[s].Load())
			sum.decisions[s].Add(p.decisions[s].Load())
		}
		sum.stageBytes.Add(p.stageBytes.Load())
		for s := range siteNum {
			for b := range bucketNames {
				sum.hist[s].calls[b].Add(p.hist[s].calls[b].Load())
				sum.hist[s].rows[b].Add(p.hist[s].rows[b].Load())
				sum.hist[s].ns[b].Add(p.hist[s].ns[b].Load())
				for k := range 2 {
					sum.kind[s][k].calls[b].Add(p.kind[s][k].calls[b].Load())
					sum.kind[s][k].rows[b].Add(p.kind[s][k].rows[b].Load())
					sum.kind[s][k].ns[b].Add(p.kind[s][k].ns[b].Load())
				}
			}
		}
	}
	prep := map[string]any{}
	for s, site := range []string{"playout", "look"} {
		ph := map[string]any{}
		for k, name := range phNames {
			ph[name] = map[string]int64{"ns": sum.phNs[s][k].Load(), "n": sum.phN[s][k].Load()}
		}
		dec := sum.decisions[s].Load()
		cb := sum.copyBytes[s].Load()
		if s == siteLook {
			cb += sum.stageBytes.Load()
		}
		ph["imagined_decisions"] = dec
		ph["copy_bytes"] = sum.copyBytes[s].Load()
		ph["state_copies"] = sum.copies[s].Load()
		if s == siteLook {
			ph["stage_bytes"] = sum.stageBytes.Load()
		}
		if dec > 0 {
			ph["bytes_per_imagined_decision"] = float64(cb) / float64(dec)
		}
		prep[site] = ph
	}
	batches := map[string]any{}
	for s, name := range siteNames {
		if sum.hist[s].calls[0].Load() == 0 && histMap(&sum.hist[s])["total_calls"].(int64) == 0 {
			continue
		}
		batches[name] = map[string]any{"all": histMap(&sum.hist[s]), "policy": histMap(&sum.kind[s][0]),
			"value": histMap(&sum.kind[s][1])}
	}
	ratio := map[string]int64{}
	for i, name := range []string{"<1.1", "<1.25", "<1.5", "<2", "<3", ">=3"} {
		ratio[name] = p254Bar.ratio[i].Load()
	}
	bar := map[string]any{"rounds": p254Bar.rounds.Load(), "worker_rounds": p254Bar.workers.Load(),
		"busy_ns": p254Bar.busyNs.Load(), "wait_ns": p254Bar.waitNs.Load(), "slowest_ns": p254Bar.slowNs.Load(),
		"wall_ns": p254Bar.wallNs.Load(), "slowest_over_mean": ratio}
	if b := p254Bar.busyNs.Load(); b > 0 {
		bar["wait_share"] = float64(p254Bar.waitNs.Load()) / float64(b+p254Bar.waitNs.Load())
	}
	return map[string]any{"on": prof254On, "shards": len(shards), "prep": prep, "batches": batches, "barriers": bar,
		"buckets": bucketNames}
}

// resetProf254 zeroes every counter (tests).
func resetProf254() {
	p254Reg.Lock()
	for _, p := range p254Reg.shards {
		*p = p254{}
	}
	p254Reg.Unlock()
	p254Bar.rounds.Store(0)
	p254Bar.workers.Store(0)
	p254Bar.busyNs.Store(0)
	p254Bar.waitNs.Store(0)
	p254Bar.slowNs.Store(0)
	p254Bar.wallNs.Store(0)
	for i := range p254Bar.ratio {
		p254Bar.ratio[i].Store(0)
	}
}
