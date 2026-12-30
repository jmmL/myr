package organic

import (
	"fmt"
	"math"
	"os"
	"path/filepath"
	"reflect"
	"runtime"
	"sync"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

func heapMB() float64 {
	runtime.GC()
	runtime.GC()
	var m runtime.MemStats
	runtime.ReadMemStats(&m)
	return float64(m.HeapAlloc) / (1 << 20)
}

// playChunk plays a few raw games on a fresh Env with the full closed list (as playout_eval's chunks do) and frees
// it as org_free does (close: also Close).
func playChunk(t *testing.T, decks []string, seed int, close bool) {
	const pool = "../../draft-zero/data/gorge/pool.tsv"
	var deals []Deal
	for k := 0; k < 4; k++ {
		deals = append(deals, Deal{A: (seed + k) % len(decks), B: (seed + k + 3) % len(decks), Seed: uint64(seed*10 + k), Learner: -1})
	}
	e, b := newTestEnv(t, Config{Decks: decks, Batch: 4, Seed: uint64(seed), Opp: OppSelf, Deals: deals,
		OppBelief: 28366, OppBeliefPool: pool})
	acts := make([]int32, 4)
	for step := 0; step < 100000; step++ {
		any := false
		for i := range acts {
			acts[i] = 0
			if b.Active[i] == 1 {
				any = true
				acts[i] = int32(splitmix(uint64(b.Deal[i])<<32|uint64(step)) % uint64(b.NOpt[i]))
			}
		}
		if !any {
			break
		}
		if err := e.Step(acts); err != nil {
			t.Fatal(err)
		}
	}
	if close {
		e.Close()
	}
}

// TestEnvCloseReleasesTables: an Env's matchup tables (with the closed list, about the size of the belief decks'
// card pool each) are registered globally in dirac; before Close they outlived the Env, so a process that makes an
// Env per chunk (playout_eval) grew by every chunk's tables. With Close they are released.
func TestEnvCloseReleasesTables(t *testing.T) {
	const pool = "../../draft-zero/data/gorge/pool.tsv"
	if _, err := os.Stat(pool); err != nil {
		t.Skip("pool not found")
	}
	files, _ := filepath.Glob("../../draft-zero/data/gorge/decks/*.json")
	if len(files) < 40 {
		t.Skip("pool decks not found")
	}
	decks := files[:40]
	for _, close := range []bool{false, true} {
		t0, h0 := dirac.RegisteredTables(), heapMB()
		for c := 0; c < 3; c++ {
			playChunk(t, decks, 7*c+1, close)
			t.Logf("close=%v chunk %d: tables %d (+%d), heap %.0f MB (+%.0f)", close, c, dirac.RegisteredTables(),
				dirac.RegisteredTables()-t0, heapMB(), heapMB()-h0)
		}
		if close && dirac.RegisteredTables() != t0 {
			t.Fatalf("Close left %d tables registered", dirac.RegisteredTables()-t0)
		}
	}
}

// TestPlayoutGoRows: a seat answered in Go keeps two rows per worker (not all PlayoutRows) and plays the same games,
// picks and play-out scores as with every row.
func TestPlayoutGoRows(t *testing.T) {
	orgw := "../../organic/runs/069-speed/a3.orgw"
	if _, err := os.Stat(orgw); err != nil {
		t.Skip("no a3 export")
	}
	gemmPlain = true
	defer func() { gemmPlain = false }()
	play := func(all bool) (Stats, map[int32]int32, map[int][]string, int) {
		var mu sync.Mutex
		var env *Env
		picks := map[int][]string{}
		st, win, _ := runPlayoutEnv(t, false, func(c *Config) {
			c.GoNet, c.PlayoutWorkers, c.PlayoutAllRows = []string{orgw}, 1, all
		}, func(e *Env) {
			env = e
			e.pickHook = func(deal int, a dirac.Action, q []float64) {
				mu.Lock()
				defer mu.Unlock()
				line := fmt.Sprint(a)
				for _, x := range q {
					line += fmt.Sprintf(" %x", math.Float64bits(x))
				}
				picks[deal] = append(picks[deal], line)
			}
		})
		clearWall(&st) // both wall-clock: PoMsHist (214) bins searched moves by time
		return st, win, picks, len(env.slots[0].mseat[0].po.workers[0].rows)
	}
	st0, win0, p0, r0 := play(true)
	st1, win1, p1, r1 := play(false)
	t.Logf("rows %d then %d; %d decisions, %d play-outs", r0, r1, st0.PoDecisions, st0.PoPlayouts)
	if r0 != 6 || r1 != 2 {
		t.Fatalf("rows %d and %d, want 6 and 2", r0, r1)
	}
	if st0 != st1 || !reflect.DeepEqual(win0, win1) || !reflect.DeepEqual(p0, p1) || st0.PoDecisions == 0 {
		t.Fatalf("games differ:\n%+v\n%+v", st0, st1)
	}
}
