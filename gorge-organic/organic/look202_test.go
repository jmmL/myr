package organic

import (
	"fmt"
	"math"
	"os"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

const (
	look202Net  = "../../organic/runs/170-retrain-corrected/pick/final.orgw" // a7
	look202Pool = "../../draft-zero/data/gorge/pool.tsv"
)

func look202Skip(t *testing.T) {
	t.Helper()
	for _, p := range []string{look202Net, look202Pool} {
		if _, err := os.Stat(p); err != nil {
			t.Skip(p + " not found")
		}
	}
}

type lookEnd struct{ winner, turns, code int32 }

// runLookEnv, when set, edits the Env runLook made before it plays (hooks).
var runLookEnv func(e *Env)

// runLook plays deals in search mode, every model in Go (a7), and returns each deal's end and the stats.
func runLook(t *testing.T, deals []Deal, games, rows int, edit func(*Config)) (map[int]lookEnd, Stats) {
	t.Helper()
	cfg := Config{Decks: sampleDecks(t, 4), Batch: games * (1 + rows), Opp: OppSelf, Deals: deals, Mulligans: 2,
		Search: true, GoNet: []string{look202Net, look202Net}, DealRng: true, MaxDecisions: 4000,
		OppBelief: 400, OppBeliefPool: look202Pool, Workers: games}
	if rows > 0 {
		cfg.Playout, cfg.OppPlayout, cfg.PlayoutRows, cfg.PlayoutTurns, cfg.PlayoutDepth = 4, 4, rows, 2, 40
		cfg.PlayoutCap, cfg.PlayoutTau, cfg.OppPlayoutTau, cfg.GoThreads = 4, 0.0067, 0.0067, 2
	}
	if edit != nil {
		edit(&cfg)
	}
	e, b := newTestEnv(t, cfg)
	if runLookEnv != nil {
		runLookEnv(e)
	}
	O, B := e.Config().Options, e.Config().Batch
	sb := &SearchBuffers{Model: make([]int32, B), Logits: make([]float32, B*O), Value: make([]float32, B)}
	if err := e.BindSearch(sb); err != nil {
		t.Fatal(err)
	}
	ends := map[int]lookEnd{}
	collect := func() {
		for i := range b.EndGame {
			if b.EndGame[i] >= 0 {
				ends[int(b.EndDeal[i])] = lookEnd{b.EndWinner[i], b.EndTurns[i], b.EndCode[i]}
			}
		}
	}
	if err := e.SearchReset(); err != nil {
		t.Fatal(err)
	}
	for step := 0; step < 1000000; step++ {
		collect()
		for i := range b.Active {
			if b.Active[i] == 1 {
				t.Fatal("a row reached the caller although every model is in Go")
			}
		}
		done := true
		for _, sl := range e.slots {
			done = done && sl.done
		}
		if done {
			break
		}
		if err := e.SearchStep(); err != nil {
			t.Fatal(err)
		}
	}
	collect()
	if len(ends) != len(deals) {
		t.Fatalf("%d of %d deals ended", len(ends), len(deals))
	}
	return ends, e.Stats()
}

func lookDeals(n int, seed uint64) []Deal {
	var deals []Deal
	for k := 0; k < n; k++ {
		deals = append(deals, Deal{A: k % 4, B: (k + 1) % 4, Seed: seed + uint64(k), Learner: k % 2})
	}
	return deals
}

// TestLookRawUnchangedAtHugeTau (exp 202): with LookTau so large the offset cannot move a sample, the look-ahead
// player's games are the plain raw games exactly. So the look leaves the slot's random stream, its rows and its game
// untouched, and only its scores choose. At a working temperature it chooses differently, every deal ends, and almost
// every option is legal in its dealt worlds.
func TestLookRawUnchangedAtHugeTau(t *testing.T) {
	look202Skip(t)
	deals := lookDeals(8, 20200)
	plain, st0 := runLook(t, deals, 4, 0, nil)
	huge, st1 := runLook(t, deals, 4, 0, func(c *Config) { c.LookTau, c.LookK = []float64{1e12, 0}, 2 })
	if fmt.Sprint(plain) != fmt.Sprint(huge) {
		t.Fatalf("huge-tau look changed the games:\n%v\n%v", plain, huge)
	}
	if st0.LookDec != 0 || st1.LookDec == 0 || st1.LookEvals == 0 {
		t.Fatalf("look counters: off %d, on %d decisions %d evals", st0.LookDec, st1.LookDec, st1.LookEvals)
	}
	look, st2 := runLook(t, deals, 4, 0, func(c *Config) { c.LookTau = []float64{0.03, 0} })
	if fmt.Sprint(plain) == fmt.Sprint(look) {
		t.Fatal("the look-ahead player at tau 0.03 played every game exactly as raw")
	}
	pairs := st2.LookEvals + st2.LookEnds + st2.LookMiss
	if st2.LookMiss*50 > pairs {
		t.Fatalf("%d of %d option-world pairs missed", st2.LookMiss, pairs)
	}
	t.Logf("tau 0.03: %d look decisions, %d evals, %d ends, %d misses, %.1f ms per look", st2.LookDec,
		st2.LookEvals, st2.LookEnds, st2.LookMiss, float64(st2.LookNanos)/float64(st2.LookDec)/1e6)
	// model 1 never looks
	again, _ := runLook(t, deals, 2, 0, func(c *Config) { c.LookTau = []float64{0.03, 0} })
	if fmt.Sprint(again) != fmt.Sprint(look) {
		t.Fatal("look-ahead games depend on the number of game slots")
	}
}

// TestLookPlayoutUnchangedAtHugeTau (exp 202): the imagined-game look-ahead player at a huge temperature plays the
// same imagined moves, so the searched games are unchanged; at a working temperature it runs and every deal ends.
func TestLookPlayoutUnchangedAtHugeTau(t *testing.T) {
	look202Skip(t)
	deals := lookDeals(4, 20210)
	plain, _ := runLook(t, deals, 2, 4, nil)
	huge, st1 := runLook(t, deals, 2, 4, func(c *Config) { c.PlayoutLookTau = []float64{1e12, 0} })
	if fmt.Sprint(plain) != fmt.Sprint(huge) {
		t.Fatalf("huge-tau imagined look changed the games:\n%v\n%v", plain, huge)
	}
	if st1.LookDec == 0 {
		t.Fatal("no imagined look decisions")
	}
	_, st2 := runLook(t, deals, 2, 4, func(c *Config) { c.PlayoutLookTau = []float64{0.03, 0.03} })
	t.Logf("imagined look: %d decisions, %d evals, %d misses; play-out evals %d; %.1f ms per searched move",
		st2.LookDec, st2.LookEvals, st2.LookMiss, st2.PoEvals, float64(st2.PoNanos)/float64(max(st2.PoDecisions, 1))/1e6)
}

// TestLookHiddenSwap (exp 202): look-ahead values depend only on what the deciding seat can see. At real decisions,
// re-dealing the opponent's hidden cards, or reshuffling the decider's own library, leaves every option's value
// exactly as it was (the look re-deals both before playing the option).
func TestLookHiddenSwap(t *testing.T) {
	look202Skip(t)
	const minSwaps = 40
	net, err := LoadGoNet(look202Net)
	if err != nil {
		t.Fatal(err)
	}
	decks := sampleDecks(t, 8)
	e, b := newTestEnv(t, Config{Decks: decks, Batch: 8, Seed: 20220, Workers: 1, Opp: OppSelf,
		OppBelief: 400, OppBeliefPool: look202Pool})
	choices := make([]int32, 8)
	pool := dirac.NewForkPool()
	var world dirac.State
	world.UseForkPool(pool)
	ls := e.newLookScratch(0)
	swaps := [2]int{}
	for step := 0; step < 4000 && (swaps[0] < minSwaps || swaps[1] < minSwaps); step++ {
		for i, sl := range e.slots {
			choices[i] = 0
			if b.Active[i] == 0 || b.NOpt[i] == 0 {
				continue
			}
			choices[i] = int32(splitmix(uint64(step*8+i)) % uint64(b.NOpt[i]))
			if sl.d.Kind == dirac.DkChoose || lookSkip(&sl.d) || step%3 != 0 {
				continue
			}
			e.encodeAt(sl, &sl.s, &sl.d, i, &Stats{})
			var acts []dirac.Action
			for j := 0; j < int(b.NOpt[i]); j++ {
				acts = append(acts, sl.d.Options[sl.optMap[j]])
			}
			seed := uint64(step*131 + i)
			want := slices.Clone(e.lookValues(ls, sl, i, &sl.s, &sl.d, acts, net, 2, seed, &Stats{}))
			seat := sl.d.Player
			for kind := range swaps {
				rng := dirac.NewRand(uint64(step*8+i+1), uint64(kind+1))
				world.CopyFrom(&sl.s)
				var before, after [256]dirac.CardID
				if kind == 0 {
					n := world.HiddenCards(1-seat, before[:])
					if n < 2 {
						continue
					}
					cards := before
					world.DealHidden(1-seat, &rng, cards[:n])
					world.HiddenCards(1-seat, after[:])
				} else {
					world.HiddenCards(seat, before[:])
					world.RedealOwnLibrary(seat, &rng)
					world.HiddenCards(seat, after[:])
				}
				if before == after {
					continue
				}
				var d dirac.Decision
				world.StepInto(&d)
				if d.Player != seat || d.Kind != sl.d.Kind || d.Sub != sl.d.Sub ||
					!slices.Equal(d.Options[:d.N], sl.d.Options[:sl.d.N]) {
					continue
				}
				got := e.lookValues(ls, sl, i, &world, &d, acts, net, 2, seed, &Stats{})
				for j := range want {
					if math.Abs(got[j]-want[j]) > 1e-6 {
						t.Fatalf("hidden swap (%s) changed option %d's look value %v -> %v (step %d slot %d kind %d)",
							[2]string{"opponent's hidden cards", "own library order"}[kind], j, want[j], got[j], step, i,
							sl.d.Kind)
					}
				}
				swaps[kind]++
			}
			e.encodeAt(sl, &sl.s, &sl.d, i, &Stats{}) // restore the row Step reads
		}
		if err := e.Step(choices); err != nil {
			t.Fatal(err)
		}
	}
	t.Logf("opponent hidden-card swaps: %d, own library reshuffles: %d", swaps[0], swaps[1])
	if swaps[0] < minSwaps || swaps[1] < minSwaps {
		t.Fatal("insufficient coverage")
	}
}

// TestLookConfig (exp 202): look settings without what they need are refused.
func TestLookConfig(t *testing.T) {
	look202Skip(t)
	decks := sampleDecks(t, 2)
	bad := []Config{
		{Decks: decks, Batch: 1, Opp: OppSelf, LookTau: []float64{0.03}},
		{Decks: decks, Batch: 1, Opp: OppSelf, Search: true, GoNet: []string{look202Net, look202Net}, LookTau: []float64{0.03}},
		{Decks: decks, Batch: 1, Opp: OppSelf, Search: true, GoNet: []string{look202Net, look202Net},
			OppBelief: 400, OppBeliefPool: look202Pool, PlayoutLookTau: []float64{0.03}},
	}
	for k, c := range bad {
		if _, err := New(c); err == nil {
			t.Fatalf("config %d accepted", k)
		}
	}
}

// TestPlayoutLookGreedy (exp 238): PlayoutLookGreedy off for every model leaves the imagined look-ahead games exactly
// as before; on for model 0 changes them and every deal still ends.
func TestPlayoutLookGreedy(t *testing.T) {
	look202Skip(t)
	deals := lookDeals(4, 22350)
	look := func(c *Config) { c.PlayoutLookTau = []float64{0.03, 0.03} }
	plain, _ := runLook(t, deals, 2, 4, look)
	off, _ := runLook(t, deals, 2, 4, func(c *Config) { look(c); c.PlayoutLookGreedy = []bool{false, false} })
	if fmt.Sprint(plain) != fmt.Sprint(off) {
		t.Fatalf("PlayoutLookGreedy off changed the games:\n%v\n%v", plain, off)
	}
	greedy, st := runLook(t, deals, 2, 4, func(c *Config) { look(c); c.PlayoutLookGreedy = []bool{true} })
	if fmt.Sprint(plain) == fmt.Sprint(greedy) {
		t.Fatalf("greedy imagined look changed nothing: %v", greedy)
	}
	t.Logf("greedy imagined look: %v (sampled %v); %d look decisions", greedy, plain, st.LookDec)
}
