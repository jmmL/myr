package organic

import (
	"fmt"
	"math"
	"os"
	"sync"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// TestGumbelScore (exp 173): sigma grows with the most play-outs any candidate got, as in Gumbel AlphaZero.
func TestGumbelScore(t *testing.T) {
	e := &Env{}
	po := &playout{e: e}
	po.gum = []float64{0.3, -0.2}
	po.prior = []float64{-1, 0}
	po.qn = []int{4, 2}
	got := po.gumbelScore(0, 0.6)
	want := 0.3 - 1 + (50+4)*1*0.6
	if math.Abs(got-want) > 1e-12 {
		t.Fatalf("score %v want %v", got, want)
	}
	e.cfg.GumbelCVisit, e.cfg.GumbelCScale = 10, 0.5
	if got, want := po.gumbelScore(1, 0.5), -0.2+0+(10+4)*0.5*0.5; math.Abs(got-want) > 1e-12 {
		t.Fatalf("score %v want %v", got, want)
	}
}

// TestPlayoutGumbel (exp 173): Gumbel root search plays whole games, always by halving; with a cap below the menu
// size its candidates are not always the top by logit; the same inputs give the same picks whatever the workers.
func TestPlayoutGumbel(t *testing.T) {
	play := func(gumbel bool, workers int) (Stats, map[int][]string) {
		var mu sync.Mutex
		picks := map[int][]string{}
		st, _, checked := runPlayoutEnv(t, false, func(c *Config) {
			c.Playout = 4
			c.PlayoutCap = 3
			c.PlayoutGumbel = gumbel
			c.PlayoutWorkers = workers
		}, func(e *Env) {
			e.pickHook = func(deal int, a dirac.Action, q []float64) {
				mu.Lock()
				defer mu.Unlock()
				picks[deal] = append(picks[deal], fmt.Sprint(a))
			}
		})
		if checked < st.PoEvals || st.PoDecisions == 0 || tooManyMisses(st) {
			t.Fatalf("gumbel %v: %d positions checked for %d play-out model decisions", gumbel, checked, st.PoEvals)
		}
		return st, picks
	}
	plain, p0 := play(false, 1)
	g1, p1 := play(true, 1)
	_, p3 := play(true, 3)
	if g1.PoSHDecisions == 0 || plain.PoSHDecisions != 0 {
		t.Fatalf("halved decisions: gumbel %d, plain %d", g1.PoSHDecisions, plain.PoSHDecisions)
	}
	if fmt.Sprint(p1) != fmt.Sprint(p3) {
		t.Fatal("gumbel picks depend on the worker count")
	}
	if fmt.Sprint(p0) == fmt.Sprint(p1) {
		t.Fatal("gumbel search played exactly the plain search's moves")
	}
	if g1.PoCands*4 < g1.PoPlayouts {
		t.Fatalf("gumbel spent %d play-outs, budget %d", g1.PoPlayouts, g1.PoCands*4)
	}
	t.Logf("plain: %d decisions; gumbel: %d decisions (%d halved), %d play-outs, %d overruled the top choice",
		plain.PoDecisions, g1.PoDecisions, g1.PoSHDecisions, g1.PoPlayouts,
		g1.PoOverByKind[0]+g1.PoOverByKind[1]+g1.PoOverByKind[2]+g1.PoOverByKind[3])
}

// TestGumbelTarget (exp 173): the completed-Q target sums to 1 over every option, follows Q among searched options,
// and gives an unsearched option logit + sigma(v_mix).
func TestGumbelTarget(t *testing.T) {
	e := &Env{sb: &SearchBuffers{RootQ: make([]float32, 1)}}
	acts := []dirac.Action{11, 22, 33, 44}
	inv := map[dirac.Action]int{11: 0, 22: 1, 33: 2, 44: 3}
	ent := &evalEntry{n: 4, value: 0.2}
	copy(ent.logits[:], []float32{1, 1, 0.5, 0})
	po := &playout{e: e, C: 2, acts: acts[:2], qsum: []float64{3 * 0.7, 3 * 0.4}, qn: []int{3, 3}}
	tg := make([]float32, 4)
	if !gumbelTarget(po, ent, 0, inv, tg, 4, 8, 11, e) {
		t.Fatal("no target")
	}
	var sum float64
	for _, x := range tg {
		sum += float64(x)
	}
	if math.Abs(sum-1) > 1e-5 || !(tg[0] > tg[1]) {
		t.Fatalf("target %v", tg)
	}
	// v_mix: value 0.6 in [0, 1]; prior-weighted searched mean (equal priors) 0.55; 6 play-outs
	vmix := (0.6 + 6*0.55) / 7
	want := math.Exp(0.5+53*vmix) / math.Exp(1+53*0.7) // option 2 vs option 0 (sigma = (50 + 3) x q)
	if got := float64(tg[2]) / float64(tg[0]); math.Abs(got/want-1) > 1e-3 {
		t.Fatalf("unsearched/searched ratio %v want %v", got, want)
	}
	if math.Abs(float64(e.sb.RootQ[0])-0.7) > 1e-6 {
		t.Fatalf("root q %v", e.sb.RootQ[0])
	}
	po.qn = []int{0, 0}
	if gumbelTarget(po, ent, 0, inv, tg, 4, 8, 11, e) {
		t.Fatal("target without play-outs")
	}
}

// TestRecordGumbel (exp 173): with PlayoutGumbel, every searched record row has a full target (no option left at -1)
// summing to 1; unsearched rows stay raw.
func TestRecordGumbel(t *testing.T) {
	const pool = "../../draft-zero/data/gorge/pool.tsv"
	if _, err := os.Stat(pool); err != nil {
		t.Skip("pool not found")
	}
	var deals []Deal
	for k := 0; k < 4; k++ {
		deals = append(deals, Deal{A: k % 4, B: (k + 2) % 4, Seed: uint64(1730 + k), Learner: k % 2})
	}
	const G, R = 4, 6
	cfg := Config{Decks: sampleDecks(t, 4), Batch: G * (1 + R), Opp: OppSelf, Deals: deals, Mulligans: 2,
		Search: true, Playout: 4, PlayoutCap: 4, PlayoutRows: R, PlayoutTurns: 2, PlayoutDepth: 12,
		PlayoutFrac: 0.5, PlayoutGumbel: true, Record: true, OppBelief: 400, OppBeliefPool: pool}
	e, b := newTestEnv(t, cfg)
	O := e.Config().Options
	B := G * (1 + R)
	sb := &SearchBuffers{Model: make([]int32, B), Logits: make([]float32, B*O), Value: make([]float32, B)}
	if err := e.BindSearch(sb); err != nil {
		t.Fatal(err)
	}
	if err := e.BindRecord(make([]int32, B), make([]float32, B*O), make([]float32, B)); err != nil {
		t.Fatal(err)
	}
	if err := e.BindRecordAct(make([]int32, B), make([]float32, B), make([]float32, B)); err != nil {
		t.Fatal(err)
	}
	if err := e.SearchReset(); err != nil {
		t.Fatal(err)
	}
	searched, raw, ends := 0, 0, 0
	for step := 0; step < 5000000; step++ {
		for i := range b.Active {
			if b.EndGame[i] >= 0 {
				ends++
			}
			if r := sb.Record[i]; r > 0 {
				n := int(b.NOpt[i])
				tg := sb.Target[i*O : i*O+n]
				switch r {
				case 1:
					searched++
					var sum float64
					for _, x := range tg {
						if x < 0 {
							t.Fatalf("gumbel target left option at %v", x)
						}
						sum += float64(x)
					}
					if math.Abs(sum-1) > 1e-3 || sb.RootQ[i] < 0 || sb.RootQ[i] > 1 {
						t.Fatalf("gumbel row: sum %v rootq %v", sum, sb.RootQ[i])
					}
				case 2:
					raw++
				}
			}
			if b.Active[i] == 1 {
				h := e.rowHash(i)
				for k := 0; k < O; k++ {
					h = splitmix(h)
					sb.Logits[i*O+k] = float32(h%1000)/250 - 2
				}
				h = splitmix(h)
				sb.Value[i] = float32(h%1000)/1000 - 0.5
			}
		}
		done := true
		for _, sl := range e.slots {
			if !sl.done {
				done = false
			}
		}
		if done {
			break
		}
		if err := e.SearchStep(); err != nil {
			t.Fatal(err)
		}
	}
	if ends != len(deals) || searched == 0 || raw == 0 {
		t.Fatalf("ends %d searched %d raw %d", ends, searched, raw)
	}
	t.Logf("%d searched rows with full gumbel targets, %d raw", searched, raw)
}
