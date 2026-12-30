package organic

import (
	"encoding/json"
	"fmt"
	"math"
	"strings"
	"sync"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// play309 plays 4 deals with a8's imagined look-ahead player on both seats and returns every search's choice with its
// candidates' exact scores, the deals' ends and the stats.
func play309(t *testing.T, workers int, edit func(*Config)) (map[string][]string, map[int]lookEnd, Stats) {
	t.Helper()
	var mu sync.Mutex
	picks := map[string][]string{}
	runLookEnv = func(e *Env) {
		e.pickHook = func(deal int, a dirac.Action, q []float64) {
			line := fmt.Sprint(a)
			for _, x := range q {
				line += fmt.Sprintf(" %x", math.Float64bits(x))
			}
			mu.Lock()
			defer mu.Unlock()
			k := fmt.Sprint(deal)
			picks[k] = append(picks[k], line)
		}
	}
	defer func() { runLookEnv = nil }()
	ends, st := runLook(t, lookDeals(4, 30900), 2, 4, func(c *Config) {
		c.PlayoutLookTau, c.PlayoutLookK, c.PlayoutWorkers = []float64{0.03, 0.03}, 1, workers
		edit(c)
	})
	if len(picks) != 4 || st.PoDecisions == 0 {
		t.Fatalf("%d deals searched, %d searched moves", len(picks), st.PoDecisions)
	}
	return picks, ends, st
}

type rule309 = map[string]float64

func unsure309(r ...map[string]float64) func(*Config) {
	return func(c *Config) { c.PlayoutLookUnsure = r }
}

// TestLookUnsure309Same (exp 309): every choice and every candidate's score are exactly those of the setting each rule
// should equal: always looking is no rule; never looking is a search without the look, for both models or for one
// alone; and one rule for both is the older PlayoutLookRule.
func TestLookUnsure309Same(t *testing.T) {
	look202Skip(t)
	never, always, mid := rule309{"*": 0}, rule309{"*": 2}, rule309{"priority": 0.95, "attackers": 0.5, "*": 0.8}
	for _, c := range []struct {
		name string
		a, b func(*Config)
	}{
		{"always", func(*Config) {}, unsure309(always, rule309{})},
		{"never", func(c *Config) { c.PlayoutLookTau = nil }, unsure309(never, never)},
		{"never for one", func(c *Config) { c.PlayoutLookTau = []float64{0, 0.03} }, unsure309(never)},
		{"old rule", func(c *Config) { c.PlayoutLookRule, c.LookRule = true, mid }, unsure309(mid, mid)},
	} {
		t.Run(c.name, func(t *testing.T) {
			pa, ea, _ := play309(t, 1, c.a)
			pb, eb, _ := play309(t, 1, c.b)
			if fmt.Sprint(pa) != fmt.Sprint(pb) || fmt.Sprint(ea) != fmt.Sprint(eb) {
				t.Fatal("different choices, scores or results")
			}
		})
	}
}

// TestLookUnsure309On (exp 309): a working rule looks at some choices and skips others, and gives the same scores with
// three play-out workers, batched network calls and the caches as with one worker and none of them. 247's extended look
// covers the priority choices only, so the plain look, which is what LookBatch batches, runs as well.
func TestLookUnsure309On(t *testing.T) {
	look202Skip(t)
	defer withImpl(t, GoNetCLoop)() // Accelerate's batched and single products differ in the last bit
	r := rule309{"priority": 0.95, "attackers": 0.95, "blockers": 0.95, "target": 0.95, "choose": 0.95, "modes": 0, "trig-order": 0}
	on := func(c *Config) {
		c.PlayoutLookUnsure, c.LookExt = []map[string]float64{r, r}, []bool{true, true}
		c.LookExtRule = rule309{"priority": 0.95, "*": 0}
	}
	p, ends, st := play309(t, 1, on)
	if st.LookSkip == 0 || st.LookDec == 0 || st.Ext247Stack+st.Ext247Reply == 0 {
		t.Fatalf("%d choices looked at, %d skipped, %d extended looks", st.LookDec, st.LookSkip, st.Ext247Stack+st.Ext247Reply)
	}
	p3, ends3, st3 := play309(t, 3, func(c *Config) {
		on(c)
		c.PlayoutBatch, c.LookBatch, c.LookCacheMB, c.PlayoutCacheMB = true, true, 4, 4
	})
	if st3.Lb252Calls == 0 || st3.B252Calls == 0 {
		t.Fatalf("%d batched looks, %d batched play-out calls", st3.Lb252Calls, st3.B252Calls)
	}
	if fmt.Sprint(p) != fmt.Sprint(p3) || fmt.Sprint(ends) != fmt.Sprint(ends3) || st.LookSkip != st3.LookSkip {
		t.Fatal("workers, batching or caches change the scores")
	}
	t.Logf("looked at %d of %d choices", st.LookDec, st.LookDec+st.LookSkip)
}

// TestLookUnsure309Rule (exp 309): the threshold is on the top move's probability, by the choice's kind, for the named
// model only; settings that could not do what they say are refused.
func TestLookUnsure309Rule(t *testing.T) {
	e := &Env{cfg: Config{PlayoutLookUnsure: []map[string]float64{nil, {"priority": 0.9, "blockers": 0}}}}
	lg := func(p float64) []float32 { return []float32{float32(math.Log(p / (1 - p))), 0} } // top move p
	for _, c := range []struct {
		m    int32
		k    dirac.DecisionKind
		p    float64
		want bool
	}{
		{0, dirac.DkPriority, 0.99, true}, {1, dirac.DkPriority, 0.99, false}, {1, dirac.DkPriority, 0.89, true},
		{1, dirac.DkPriority, 0.91, false}, {1, dirac.DkBlockers, 0.5, false}, {1, dirac.DkAttackers, 0.99, true},
		{2, dirac.DkPriority, 0.99, true},
	} {
		if got := e.playoutLookWanted(c.m, &dirac.Decision{Kind: c.k}, lg(c.p), 1); got != c.want {
			t.Errorf("model %d kind %d top %v: look %v, want %v", c.m, c.k, c.p, got, c.want)
		}
	}
	r, tau := []map[string]float64{{"*": 0.9}}, []float64{0.03}
	for _, c := range []Config{
		{PlayoutLookUnsure: r},
		{PlayoutLookUnsure: []map[string]float64{nil, {"*": 0.9}}, PlayoutLookTau: []float64{0.03, 0}},
		{PlayoutLookUnsure: r, PlayoutLookTau: tau, PlayoutLookRule: true},
		{PlayoutLookUnsure: []map[string]float64{{"attack": 0.9}}, PlayoutLookTau: tau},
		{PlayoutLookUnsure: []map[string]float64{{"*": -1}}, PlayoutLookTau: tau},
	} {
		if checkLookUnsure(&c) == nil {
			t.Errorf("accepted: %+v", c.PlayoutLookUnsure)
		}
	}
	if err := checkLookUnsure(&Config{PlayoutLookUnsure: r, PlayoutLookTau: tau}); err != nil {
		t.Error(err)
	}
	var c Config // the key as a match writes it, checked by New
	if err := json.Unmarshal([]byte(`{"playout_look_unsure": [null, {"priority": 0.9}]}`), &c); err != nil ||
		len(c.PlayoutLookUnsure) != 2 || c.PlayoutLookUnsure[1]["priority"] != 0.9 {
		t.Fatalf("read %v from JSON (%v)", c.PlayoutLookUnsure, err)
	}
	c.Decks, c.Batch, c.Opp = sampleDecks(t, 4), 1, OppSelf
	if _, err := New(c); err == nil || !strings.Contains(err.Error(), "playout_look_unsure") {
		t.Fatalf("New took a rule for a model without the look: %v", err)
	}
}
