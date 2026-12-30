package organic

import (
	"fmt"
	"path/filepath"
	"slices"
	"strings"
	"sync/atomic"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// TestPanicInSearchWorker: with four play-out workers an engine panic in one worker's imagined game ends that game as
// truncated, as with one worker (it used to end the process), and every later search chooses the same move from the
// same candidate scores as without the crash. Each of playout.each's ways to start workers is run.
func TestPanicInSearchWorker(t *testing.T) {
	look202Skip(t)
	defer withImpl(t, GoNetCLoop)() // bit-identical runs
	for _, name := range []string{"plain", "slow log", "worker clock"} {
		t.Run(name, func(t *testing.T) {
			resetPanicCounts(t)
			if name == "worker clock" {
				defer func(on bool) { prof254On = on }(prof254On)
				prof254On = true
			}
			run := func(at int64) (map[int]lookEnd, map[int][]string, Stats) {
				var calls atomic.Int64
				picks := map[int][]string{}
				runLookEnv = func(e *Env) {
					e.leafHook = func(int, *dirac.State, *dirac.Decision) {
						if calls.Add(1) == at {
							panic("test: panic inside an imagined game")
						}
					}
					e.pickHook = func(deal int, a dirac.Action, q []float64) {
						picks[deal] = append(picks[deal], fmt.Sprint(a, q))
					}
				}
				defer func() { runLookEnv = nil }()
				ends, st := runLook(t, lookDeals(3, 29900), 1, 16, func(c *Config) {
					c.PlayoutWorkers, c.GoThreads, c.PanicStopFrac = 4, 4, -1
					c.PlayoutLookTau = []float64{0.03, 0}
					c.PlayoutBatch, c.LookBatch = true, true
					c.Playout, c.OppPlayout, c.PlayoutStopZ, c.PlayoutStopStep = 8, 0, 2, 4
					c.MaxDecisions = 60 // the start of each game, for the test's time
					if name == "slow log" {
						c.SlowLog = filepath.Join(t.TempDir(), "slow.jsonl")
					}
				})
				return ends, picks, st
			}
			clean, want, _ := run(-1)
			crashed, got, st := run(300)
			if st.Panics != 1 || len(crashed) != 3 || crashed[0] != (lookEnd{-1, 0, EndTruncated}) {
				t.Fatalf("panics %d, ends %v", st.Panics, crashed)
			}
			for _, d := range []int{1, 2} {
				if len(want[d]) == 0 || crashed[d] != clean[d] || !slices.Equal(got[d], want[d]) {
					t.Fatalf("deal %d differs after a crash in deal 0: %d searches, ended %v; without: %d, %v", d,
						len(got[d]), crashed[d], len(want[d]), clean[d])
				}
			}
		})
	}
}

// TestPanicInAsyncSearch: the same for a search outside the lockstep (Config.PlayoutAsync): the slot rejoins a step
// before it reports the end of its game, and every deal ends.
func TestPanicInAsyncSearch(t *testing.T) {
	look202Skip(t)
	for _, workers := range []int{1, 4} {
		resetPanicCounts(t)
		var calls atomic.Int64
		runLookEnv = func(e *Env) {
			e.leafHook = func(int, *dirac.State, *dirac.Decision) {
				if n := calls.Add(1); n == 300 || n == 3000 {
					panic("test: panic inside an imagined game")
				}
			}
		}
		ends, st := runLook(t, lookDeals(6, 29900), 3, 8, func(c *Config) {
			c.PlayoutWorkers, c.GoThreads, c.PanicStopFrac, c.PlayoutAsync = workers, workers, -1, true
			c.OppPlayout, c.PlayoutDepth, c.MaxDecisions = 0, 12, 60
		})
		runLookEnv = nil
		crashed := 0
		for _, e := range ends {
			if e == (lookEnd{-1, 0, EndTruncated}) {
				crashed++
			}
		}
		if st.Panics != 2 || crashed != 2 {
			t.Fatalf("%d workers: panics %d, games ended by one %d, ends %v", workers, st.Panics, crashed, ends)
		}
	}
}

// TestPanicInRootParTree: the same for a panic in one of a decision's root-parallel trees.
func TestPanicInRootParTree(t *testing.T) {
	resetPanicCounts(t)
	var fired atomic.Bool
	rootParHook = func(n int64, extra bool) {
		if extra && n >= 2000 && fired.CompareAndSwap(false, true) {
			panic("test: panic inside a tree")
		}
	}
	defer func() { rootParHook = nil }()
	st, ends, _, _ := runRootPar(t, 4, 32)
	trunc := 0
	for _, code := range ends {
		if code == EndTruncated {
			trunc++
		}
	}
	if st.Panics != 1 || trunc != 1 || len(ends) != 8 {
		t.Fatalf("panics %d, truncated %d, ends %v", st.Panics, trunc, ends)
	}
}

// TestWorkerPanicStack: the panic raised on the caller's goroutine reads like the first one and carries its stack.
func TestWorkerPanicStack(t *testing.T) {
	defer func() {
		r := recover()
		if fmt.Sprint(r) != "test: 7" || !strings.Contains(string(panicStack(r)), "panicHere") {
			t.Fatalf("raised %v with stack\n%s", r, panicStack(r))
		}
	}()
	var wp workerPanics
	done := make(chan struct{})
	go func() {
		defer close(done)
		defer wp.catch(nil)
		panicHere(7)
	}()
	<-done
	wp.raise()
}

//go:noinline
func panicHere(n int) { panic(fmt.Sprint("test: ", n)) }
