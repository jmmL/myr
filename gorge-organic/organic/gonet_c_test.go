package organic

// Exp 153/154: the C forward (gonet_c.h) and the head-skipping ForwardWant against the Go forward and PyTorch.
//   ORGW=/path/a6.orgw go test ./organic -run 'GoNetC|GoNetWant' -bench 'GoNetImpl' -v

import (
	"math"
	"os"
	"runtime"
	"testing"
)

func (p parityCase) runWant(sc *GoScratch, r, want int, logits []float32) float32 {
	z, T, O := p.z, p.T, p.O
	var di []int32
	var dn []float32
	if d, ok := z["deck_i"]; ok {
		K := d.shape[1]
		di, dn = d.i[r*K:(r+1)*K], z["deck_n"].f[r*K:(r+1)*K]
	}
	return p.net.ForwardWant(sc, want, z["tok_f"].f[r*T*TokNF:(r+1)*T*TokNF], z["tok_i"].i[r*T*TokNI:(r+1)*T*TokNI],
		int(z["ntok"].i[r]), z["glo_f"].f[r*GloNF:(r+1)*GloNF], z["glo_i"].i[r*GloNI:(r+1)*GloNI],
		z["opt_i"].i[r*O*OptNI:(r+1)*O*OptNI], z["opt_f"].f[r*O*OptNF:(r+1)*O*OptNF], int(z["nopt"].i[r]), di, dn, logits)
}

func withImpl(t testing.TB, impl int) func() {
	old := gonetImpl
	if !SetGoNetImpl(impl) {
		t.Skip("C forward not built (no cgo)")
	}
	return func() { gonetImpl = old }
}

// TestGoNetC: each C path against the Go path (same float32 arithmetic up to summation order) and PyTorch (the
// parity bounds of TestGoNetParity), every head combination, scratch reused across positions of different sizes.
func TestGoNetC(t *testing.T) {
	p := loadParity(t)
	for _, impl := range []int{GoNetC, GoNetCLoop, GoNetCVec, GoNetCVecBlas} {
		var maxL, maxV, maxPL, maxPV float64
		flips := 0
		scG, scC := &GoScratch{}, &GoScratch{}
		lg, lc := make([]float32, p.O), make([]float32, p.O)
		for r := 0; r < p.n; r++ {
			restore := withImpl(t, GoNetGo)
			vg := p.runWant(scG, r, WantBoth, lg)
			restore()
			restore = withImpl(t, impl)
			for _, want := range []int{WantBoth, WantValue, WantLogits} {
				for j := range lc {
					lc[j] = 99
				}
				vc := p.runWant(scC, r, want, lc)
				no := int(p.z["nopt"].i[r])
				if want&WantValue != 0 {
					maxV = math.Max(maxV, math.Abs(float64(vc-vg)))
					maxPV = math.Max(maxPV, math.Abs(float64(vc-p.z["value"].f[r])))
				} else if vc != 0 {
					t.Fatalf("impl %d row %d: value %v without WantValue", impl, r, vc)
				}
				if want&WantLogits != 0 {
					bg, bc := 0, 0
					for j := 0; j < no; j++ {
						maxL = math.Max(maxL, math.Abs(float64(lc[j]-lg[j])))
						maxPL = math.Max(maxPL, math.Abs(float64(lc[j]-p.z["logits"].f[r*p.O+j])))
						if lg[j] > lg[bg] {
							bg = j
						}
						if lc[j] > lc[bc] {
							bc = j
						}
					}
					if bg != bc {
						flips++
					}
				} else if no > 0 && lc[0] != 99 {
					t.Fatalf("impl %d row %d: logits written without WantLogits", impl, r)
				}
			}
			restore()
		}
		t.Logf("impl %d, %d positions: vs Go max |logit| %.2e |value| %.2e, argmax flips %d; vs PyTorch %.2e %.2e",
			impl, p.n, maxL, maxV, flips, maxPL, maxPV)
		if maxL > 1e-4 || maxV > 1e-5 || maxPL > 1e-3 || maxPV > 1e-4 {
			t.Fatalf("impl %d differs: vs Go logits %.2e value %.2e; vs PyTorch logits %.2e value %.2e", impl, maxL, maxV, maxPL, maxPV)
		}
	}
}

// TestGoNetWant: the Go path's head skipping gives exactly the heads it computes with both.
func TestGoNetWant(t *testing.T) {
	p := loadParity(t)
	defer withImpl(t, GoNetGo)()
	sc := &GoScratch{}
	a, b := make([]float32, p.O), make([]float32, p.O)
	for r := 0; r < p.n; r++ {
		v := p.runWant(sc, r, WantBoth, a)
		if v2 := p.runWant(sc, r, WantValue, b); v2 != v {
			t.Fatalf("row %d: value %v alone, %v with logits", r, v2, v)
		}
		if v3 := p.runWant(sc, r, WantLogits, b); v3 != 0 {
			t.Fatalf("row %d: value %v without WantValue", r, v3)
		}
		for j := 0; j < int(p.z["nopt"].i[r]); j++ {
			if a[j] != b[j] {
				t.Fatalf("row %d option %d: logit %v alone, %v with value", r, j, b[j], a[j])
			}
		}
	}
}

// BenchmarkGoNetImpl: CPU time per position for each forward and head set (BenchmarkGoNet measures the default).
func BenchmarkGoNetImpl(b *testing.B) {
	p := loadParity(b)
	for _, c := range []struct {
		name       string
		impl, want int
	}{{"go", GoNetGo, WantBoth}, {"go-value", GoNetGo, WantValue}, {"go-logits", GoNetGo, WantLogits},
		{"c", GoNetC, WantBoth}, {"c-value", GoNetC, WantValue}, {"c-logits", GoNetC, WantLogits},
		{"cloop", GoNetCLoop, WantBoth}, {"cloop-value", GoNetCLoop, WantValue}, {"cloop-logits", GoNetCLoop, WantLogits},
		{"vec", GoNetCVec, WantBoth}, {"vec-value", GoNetCVec, WantValue}, {"vec-logits", GoNetCVec, WantLogits},
		{"vecblas", GoNetCVecBlas, WantBoth}} {
		b.Run(c.name, func(b *testing.B) {
			defer withImpl(b, c.impl)()
			sc := &GoScratch{}
			logits := make([]float32, p.O)
			b.ResetTimer()
			c0 := cpuNanos()
			for i := 0; i < b.N; i++ {
				p.runWant(sc, i%p.n, c.want, logits)
			}
			b.ReportMetric(float64(cpuNanos()-c0)/float64(b.N), "cpu-ns/pos")
		})
	}
}

// TestGoNetDefault (exp 154 verdict): the one-call C forward is the default on darwin unless ORGANIC_GONET says
// otherwise; elsewhere the Go forward stays the default.
func TestGoNetDefault(t *testing.T) {
	env := os.Getenv("ORGANIC_GONET")
	want := GoNetGo
	switch {
	case env == "c":
		want = GoNetC
	case env == "cloop":
		want = GoNetCLoop
	case env == "vec":
		want = GoNetCVec
	case env == "vecblas":
		want = GoNetCVecBlas
	case env == "" && runtime.GOOS == "darwin" && gonetCLoad != nil:
		want = GoNetC
	}
	if gonetImpl != want {
		t.Fatalf("default forward %d, want %d (GOOS %s, ORGANIC_GONET=%q)", gonetImpl, want, runtime.GOOS, env)
	}
}
