package organic

import (
	"bufio"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// TestCoupledPolicyMove (exp 209): the coupled policy move has the policy's distribution whatever the played
// distribution, and equals the played move as often as the overlap of the two (maximal coupling).
func TestCoupledPolicyMove(t *testing.T) {
	cases := [][2][]float64{
		{{0.7, 0.2, 0.1}, {0.2, 0.7, 0.1}},
		{{0.5, 0.5, 0, 0}, {0.1, 0.1, 0.4, 0.4}},
		{{0.25, 0.25, 0.25, 0.25}, {0, 0, 1, 0}}, // greedy play: q a point mass
		{{0.9, 0.1}, {0.9, 0.1}},
	}
	for ci, c := range cases {
		p, q := c[0], c[1]
		const N = 400000
		got := make([]float64, len(p))
		same := 0.0
		x := uint64(ci + 1)
		for i := 0; i < N; i++ {
			x = splitmix(x)
			u := float64(x>>11) / (1 << 53)
			a := len(q) - 1
			for j := range q {
				if u -= q[j]; u < 0 {
					a = j
					break
				}
			}
			x = splitmix(x)
			u1 := float64(x>>11) / (1 << 53)
			x = splitmix(x)
			u2 := float64(x>>11) / (1 << 53)
			b := coupledPolicyMove(p, q, a, u1, u2)
			got[b]++
			if b == a {
				same++
			}
		}
		overlap := 0.0
		for j := range p {
			got[j] /= N
			overlap += math.Min(p[j], q[j])
			if math.Abs(got[j]-p[j]) > 0.004 {
				t.Fatalf("case %d: coupled move marginal %v, want %v", ci, got, p)
			}
		}
		if math.Abs(same/N-overlap) > 0.004 {
			t.Fatalf("case %d: same %.4f, overlap %.4f", ci, same/N, overlap)
		}
	}
}

// TestLookRuleParse (exp 209): thresholds by kind, "*" for the rest, unknown kinds refused.
func TestLookRuleParse(t *testing.T) {
	r := map[string]float64{"priority": 0.9, "*": 0}
	if lookThreshold(r, dirac.DkPriority) != 0.9 || lookThreshold(r, dirac.DkTarget) != 0 ||
		lookThreshold(nil, dirac.DkTarget) <= 1 || lookThreshold(map[string]float64{"target": 0.5}, dirac.DkBlockers) <= 1 {
		t.Fatal("look_rule thresholds")
	}
	if checkLookRule(r) != nil || checkLookRule(map[string]float64{"attack": 1}) == nil ||
		checkLookRule(map[string]float64{"target": -1}) == nil {
		t.Fatal("look_rule validation")
	}
	if p := topProb([]float32{0, float32(math.Log(3))}, 1); math.Abs(p-0.75) > 1e-6 {
		t.Fatalf("topProb %v", p)
	}
}

// TestLookRuleAndLog (exp 209, needs a7): an always-look rule, and the log with forks on every looked decision,
// leave the look-ahead player's games exactly as exp 202 plays them (the forks run on copies and draw nothing from the
// slot's stream). A never-look rule plays a7 raw exactly. The log has one line per looked model-0 decision, its
// forks end 0 / 0.5 / 1, and the coupled policy move equals the played one about as often as the overlap predicts.
func TestLookRuleAndLog(t *testing.T) {
	look202Skip(t)
	deals := lookDeals(8, 20900)
	plain, _ := runLook(t, deals, 4, 0, nil)
	look, st0 := runLook(t, deals, 4, 0, func(c *Config) { c.LookTau = []float64{0.03, 0} })
	always, _ := runLook(t, deals, 4, 0, func(c *Config) {
		c.LookTau, c.LookRule = []float64{0.03, 0}, map[string]float64{"*": 1.01}
	})
	never, stN := runLook(t, deals, 4, 0, func(c *Config) {
		c.LookTau, c.LookRule = []float64{0.03, 0}, map[string]float64{"*": 0}
	})
	if fmt.Sprint(always) != fmt.Sprint(look) {
		t.Fatal("an always-look rule changed the look-ahead games")
	}
	if fmt.Sprint(never) != fmt.Sprint(plain) || stN.LookDec != 0 || stN.LookSkip == 0 {
		t.Fatalf("a never-look rule is not a7 raw (look decisions %d, skipped %d)", stN.LookDec, stN.LookSkip)
	}
	log := filepath.Join(t.TempDir(), "look.jsonl")
	logged, st1 := runLook(t, deals, 4, 0, func(c *Config) {
		c.LookTau, c.LookLog, c.LookForkP = []float64{0.03, 0}, log, 1
	})
	if fmt.Sprint(logged) != fmt.Sprint(look) {
		t.Fatal("the log and its forks changed the games")
	}
	f, err := os.Open(log)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	var n, forks, same int
	var overlap float64
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		var r LookRec
		if err := json.Unmarshal(sc.Bytes(), &r); err != nil {
			t.Fatal(err)
		}
		n++
		overlap += 1 - r.TV
		if r.Same {
			same++
			continue
		}
		forks++
		for _, w := range []*float64{r.WinA, r.WinB} {
			if w == nil || *w != 0 && *w != 0.5 && *w != 1 {
				t.Fatalf("fork result %v", w)
			}
		}
	}
	if int64(n) > st0.LookDec || n == 0 || forks == 0 || int64(forks) != st1.LookForks {
		t.Fatalf("log lines %d (look decisions %d), forks %d (counted %d)", n, st0.LookDec, forks, st1.LookForks)
	}
	if d := math.Abs(float64(same)-overlap) / float64(n); d > 0.1 {
		t.Fatalf("same %d of %d, overlap predicts %.0f", same, n, overlap)
	}
	t.Logf("%d logged decisions, %d forks (%.1f%%), same %d, overlap %.0f", n, forks, 100*float64(forks)/float64(n),
		same, overlap)
}
