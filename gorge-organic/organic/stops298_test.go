package organic

import (
	"bytes"
	"encoding/json"
	"fmt"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
)

const j2Net298 = "../../organic/runs/239-mh3-joint/J2/final.orgw" // the MH3 network (exp 239)

// mirrorEntries298: a deck whose games often stop: its Treasures fill the battlefield (its cards are in pool fdnblbmh3).
var mirrorEntries298 = []cardset.Entry{{Name: "Brass's Bounty", Count: 16}, {Name: "Mountain", Count: 24}}

func mirrorDeck298(t *testing.T) string {
	t.Helper()
	type card struct {
		Name  string `json:"name"`
		Count int    `json:"count"`
	}
	var cards []card
	for _, c := range mirrorEntries298 {
		cards = append(cards, card{c.Name, c.Count})
	}
	raw, err := json.Marshal(map[string]any{"name": "mirror", "format": "limited", "cards": cards})
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(t.TempDir(), "mirror.json")
	if err := os.WriteFile(path, raw, 0o644); err != nil {
		t.Fatal(err)
	}
	return path
}

// TestStopsCounted298 (exp 298): a full battlefield stops the game. Such games
// are counted in CapStops, apart from real draws, named in the move trace, and every one is in Draws too. skipStop
// holds at such an end only with stall_skip, and never in a game still going.
func TestStopsCounted298(t *testing.T) {
	entries, path := mirrorEntries298, mirrorDeck298(t)
	trace := filepath.Join(filepath.Dir(path), "trace.jsonl")
	var deals []Deal
	for k := 0; k < 120; k++ {
		deals = append(deals, Deal{Seed: uint64(29800 + k), Learner: k % 2})
	}
	e, b := newTestEnv(t, Config{Decks: []string{path}, Batch: 2, Deals: deals, Set: "fdnblbmh3", Opp: OppSelf, Workers: 1,
		MoveTrace: trace})
	rng := uint64(298)
	actions := make([]int32, 2)
	draws, stopped := 0, 0
	var bad dirac.State
	for step := 0; step < 400000 && (b.Active[0] != 0 || b.Active[1] != 0); step++ {
		for i := range actions {
			rng = splitmix(rng)
			actions[i] = int32(rng % uint64(max(b.NOpt[i], 1)))
		}
		if err := e.Step(actions); err != nil {
			t.Fatal(err)
		}
		for i := range b.EndGame {
			if b.EndGame[i] >= 0 && b.EndCode[i] == EndDraw {
				draws++
			}
		}
	}
	st := e.Stats()
	t.Logf("%d games: %d draws, of them %d stopped at an interaction and %d at a limit", st.Games, st.Draws, st.RuleStops, st.CapStops)
	if st.CapStops == 0 || st.RuleStops+st.CapStops > st.Draws || st.Draws != int64(draws) {
		t.Fatalf("stops %d + %d, draws %d (end codes %d), games %d", st.RuleStops, st.CapStops, st.Draws, draws, st.Games)
	}
	lines, err := os.ReadFile(trace)
	if err != nil {
		t.Fatal(err)
	}
	if n := bytes.Count(lines, []byte(`"stop":"board"`)); int64(n) != st.CapStops {
		t.Fatalf("the move trace names %d stopped games, counted %d", n, st.CapStops)
	}

	set, err := cardset.ByName("fdnblbmh3")
	if err != nil {
		t.Fatal(err)
	}
	tbl, a, c, err := set.Matchup(entries, entries)
	if err != nil {
		t.Fatal(err)
	}
	dirac.Register(tbl)
	for g := 0; g < 200 && stopped == 0; g++ {
		var s dirac.State
		s.InitN(tbl, [dirac.MaxSeats][]dirac.CardID{a, c}, 2, uint64(29800+g), dirac.PlayConfig())
		var d dirac.Decision
		if (&Env{cfg: Config{StallSkip: true}}).skipStop(&s) {
			t.Fatal("a game still going counts as stopped")
		}
		for step := 0; step < 4000; step++ {
			s.StepInto(&d)
			if d.Kind == dirac.DkNone || s.Over() {
				break
			}
			rng = splitmix(rng)
			s.Apply(d.Options[rng%uint64(d.N)])
		}
		if gameStopped(&s) {
			stopped++
			bad.CopyFrom(&s)
		}
	}
	if stopped == 0 {
		t.Fatal("no direct game stopped")
	}
	if (&Env{}).skipStop(&bad) || !(&Env{cfg: Config{StallSkip: true}}).skipStop(&bad) {
		t.Fatal("a stopped game is skipped with stall_skip, and only then")
	}
}

// TestFillStopped298 (exp 298): a stopped play-out gets the mean of the finished ones of its own world; a world where
// every candidate stopped stays unscored; nothing else changes.
func TestFillStopped298(t *testing.T) {
	jobK := []int32{0, 0, 0, 1, 1, 1, 2, 2, 2}
	val := []float64{1, 0, 0, 0.25, 0, 0.5, 0, 0, 0}
	got := []bool{true, false, true, true, true, true, false, false, false}
	stopped := []bool{false, true, false, false, false, false, true, true, true}
	fillStopped(jobK, val, got, stopped)
	wantVal := []float64{1, 0.5, 0, 0.25, 0, 0.5, 0, 0, 0}
	wantGot := []bool{true, true, true, true, true, true, false, false, false}
	if !slices.Equal(val, wantVal) || !slices.Equal(got, wantGot) {
		t.Fatalf("val %v got %v, want %v %v", val, got, wantVal, wantGot)
	}
}

// TestStallSkipSearch298 (exp 298): searched games of the decks whose imagined games often stop finish with stall_skip,
// play-outs and looks do stop, the run repeats exactly, and the switch changes what the searches score there (what a stop
// is worth is TestFillStopped298's). Without stops (the sample decks) the switch changes nothing.
func TestStallSkipSearch298(t *testing.T) {
	look202Skip(t)
	defer withImpl(t, GoNetCLoop)() // bit-identical runs (Accelerate can differ in a last bit)
	if _, err := os.Stat(j2Net298); err != nil {
		t.Skip("no MH3 network")
	}
	mirror := mirrorDeck298(t) // the searcher's closed list is this deck alone, so imagined games meet the stop too
	dir := filepath.Dir(mirror)
	pool := filepath.Join(dir, "pool.tsv")
	raw, err := os.ReadFile(mirror)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(dir, "decks"), 0o755); err != nil {
		t.Fatal(err)
	}
	for f, x := range map[string][]byte{pool: []byte("deck\tsplit\tcolors\tmain_colors\tcards\nmirror\ttrain\tURG\tURG\t40\n"),
		filepath.Join(dir, "decks", "mirror.json"): raw} {
		if err := os.WriteFile(f, x, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	for name, ext := range map[string][]bool{"look": nil, "extended look": {true, true}} { // exp 297: 247's look skips stops too
		t.Run(name, func(t *testing.T) {
			run := func(skip bool, decks []string, deals []Deal) (map[int]lookEnd, Stats) {
				return runLook(t, deals, 2, 16, func(c *Config) {
					if decks != nil {
						c.Decks, c.Set, c.CardsCompat, c.PlCtr = decks, "fdnblbmh3", "fdn,fdnblb", true
						c.GoNet = []string{j2Net298, j2Net298}
						c.OppBeliefPool, c.OppBeliefPools = "", []string{pool}
					}
					c.StallSkip, c.PlayoutLookTau, c.PlayoutBatch, c.LookBatch = skip, []float64{0.03, 0.03}, true, true
					c.LookExt = ext
				})
			}
			deals := make([]Deal, 6)
			for k := range deals {
				deals[k] = Deal{Seed: uint64(29820 + k), Learner: k % 2}
			}
			a, st := run(true, []string{mirror}, deals)
			b, _ := run(true, []string{mirror}, deals)
			t.Logf("%d games, %d real stops, %d of %d play-outs and %d of %d looks stopped", st.Games, st.RuleStops, st.PoStalls, st.PoPlayouts, st.LookStalls, st.LookEvals)
			if st.PoStalls == 0 || st.LookStalls == 0 || len(a) != len(deals) || !maps.Equal(a, b) {
				t.Fatalf("play-out stops %d, look stops %d, ends %v and %v", st.PoStalls, st.LookStalls, a, b)
			}
			if _, s2 := run(false, []string{mirror}, deals); s2.PoStalls == 0 || s2.LookEvals == st.LookEvals {
				t.Fatalf("the switch changed nothing in games with stops: %d and %d looks", s2.LookEvals, st.LookEvals)
			}
			on, s1 := run(true, nil, lookDeals(4, 29840))
			off, s0 := run(false, nil, lookDeals(4, 29840))
			if s0.PoStalls+s0.LookStalls != 0 || !maps.Equal(on, off) || s1.PoPlayouts != s0.PoPlayouts || s1.LookEvals != s0.LookEvals {
				t.Fatalf("the switch changed games without stops (%d play-outs and %d looks stopped): %v and %v", s0.PoStalls, s0.LookStalls, on, off)
			}
		})
	}
}

// TestPanicInSearchLeavesNoRows298 (exp 298): one imagined game panics while its rows wait for the network. The slot's
// next game must start with no play-out row busy (before the fix 7 were, and its first search played them on), and
// every later search must choose the same move from the same candidate scores as without the crash.
func TestPanicInSearchLeavesNoRows298(t *testing.T) {
	look202Skip(t)
	defer withImpl(t, GoNetCLoop)() // bit-identical runs
	resetPanicCounts(t)
	run := func(at int) (map[int]lookEnd, map[int][]string, Stats) {
		calls, picks, checked := 0, map[int][]string{}, false
		runLookEnv = func(e *Env) {
			e.leafHook = func(int, *dirac.State, *dirac.Decision) {
				if calls++; calls == at {
					panic("test: panic inside an imagined game")
				}
				if po := e.slots[0].mseat[0].po; at > 0 && calls > at && !checked && !po.inGo { // the next real decision
					checked = true
					for _, w := range po.workers {
						for _, r := range w.rows {
							if r.job >= 0 || w.live != 0 {
								t.Errorf("row %d still plays job %d of the crashed game (live %d)", r.row, r.job, w.live)
							}
						}
					}
				}
			}
			e.pickHook = func(deal int, a dirac.Action, q []float64) {
				picks[deal] = append(picks[deal], fmt.Sprint(a, q))
			}
		}
		defer func() {
			runLookEnv = nil
			if at > 0 && !checked {
				t.Error("no decision after the crash was checked")
			}
		}()
		ends, st := runLook(t, lookDeals(3, 29900), 1, 16, func(c *Config) {
			c.PlayoutWorkers, c.GoThreads, c.PanicStopFrac = 1, 1, -1
			c.PlayoutLookTau = []float64{0.03, 0}
			c.PlayoutBatch, c.LookBatch = true, true
			c.Playout, c.OppPlayout, c.PlayoutStopZ, c.PlayoutStopStep = 8, 0, 2, 4
		})
		return ends, picks, st
	}
	clean, want, _ := run(-1)
	crashed, got, st := run(300)
	if st.Panics != 1 || len(crashed) != 3 || crashed[0].code != EndTruncated {
		t.Fatalf("panics %d, ends %v", st.Panics, crashed)
	}
	for _, d := range []int{1, 2} {
		if len(want[d]) == 0 || crashed[d] != clean[d] {
			t.Fatalf("deal %d: %d searches, ended %v after a crash in deal 0, %v without", d, len(want[d]), crashed[d], clean[d])
		}
		if !slices.Equal(got[d], want[d]) {
			for k := range want[d] {
				if k >= len(got[d]) || got[d][k] != want[d][k] {
					t.Fatalf("deal %d, search %d after a crash in deal 0:\n%v\nwithout:\n%s", d, k, got[d][k:min(k+1, len(got[d]))], want[d][k])
				}
			}
			t.Fatalf("deal %d: %d searches after a crash, %d without", d, len(got[d]), len(want[d]))
		}
	}
}
