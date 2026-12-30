//go:build cgo

package organic

import (
	"math"
	"math/rand"
	"testing"
)

var nan32, inf32 = float32(math.NaN()), float32(math.Inf(1))

func relErr(got float32, want float64) float64 {
	return math.Abs(float64(got)-want) / math.Max(math.Abs(want), 1e-30)
}

// TestVecMaths (exp 295): gonet_vec.h against double-precision references over many lengths, and NaN in -> NaN out
// (the callers turn a NaN logit into -30; -ffast-math would have deleted that guard).
func TestVecMaths(t *testing.T) {
	if !gonetVecBuilt {
		t.Skip("no vector maths on this architecture")
	}
	rng := rand.New(rand.NewSource(295))
	var worst float64
	for x := -87.0; x <= 1; x += 0.0007 {
		v := []float32{float32(x)}
		vecExp(v)
		worst = math.Max(worst, relErr(v[0], math.Exp(float64(float32(x)))))
	}
	t.Logf("exp: max relative error %.2g", worst)
	if worst > 2.5e-7 {
		t.Fatalf("exp relative error %g", worst)
	}
	v := []float32{0, -1000, -inf32, nan32}
	vecExp(v)
	if v[0] != 1 || v[1] > 2e-38 || v[1] < 0 || v[2] > 2e-38 || v[2] < 0 || v[3] == v[3] {
		t.Fatalf("exp of 0, -1000, -inf, nan: %v", v)
	}
	for n := 1; n <= 70; n++ {
		x := make([]float32, n+1)
		for i := range x {
			x[i] = float32(rng.NormFloat64() * 3)
		}
		x[n] = 77 // one past the end: must stay
		g := append([]float32(nil), x...)
		vecGelu(g[:n])
		for i := 0; i < n; i++ {
			want := 0.5 * float64(x[i]) * (1 + math.Erf(float64(x[i])/math.Sqrt2))
			if math.Abs(float64(g[i])-want) > 2e-6 {
				t.Fatalf("gelu n %d: %v -> %v, want %v", n, x[i], g[i], want)
			}
		}
		s := append([]float32(nil), x...)
		vecSoftmax(s[:n], 0.25)
		var sum, got float64
		for i := 0; i < n; i++ {
			sum += math.Exp(float64(x[i]) * 0.25)
		}
		for i := 0; i < n; i++ {
			if e := relErr(s[i], math.Exp(float64(x[i])*0.25)/sum); e > 2e-6 {
				t.Fatalf("softmax n %d entry %d: relative error %g", n, i, e)
			}
			got += float64(s[i])
		}
		if math.Abs(got-1) > 1e-5 || g[n] != 77 || s[n] != 77 {
			t.Fatalf("softmax n %d: sum %v; past the end %v %v", n, got, g[n], s[n])
		}
		// layer norm, two rows
		w, b, l := make([]float32, n), make([]float32, n), make([]float32, 2*n+1)
		for i := 0; i < n; i++ {
			w[i], b[i] = float32(rng.NormFloat64()), float32(rng.NormFloat64())
			l[i], l[n+i] = x[i], 5+x[i]*0.01
		}
		l[2*n] = 77
		in := append([]float32(nil), l...)
		vecLayerNorm(l, 2, n, w, b)
		for r := 0; r < 2; r++ {
			var mu, vr float64
			for i := 0; i < n; i++ {
				mu += float64(in[r*n+i]) / float64(n)
			}
			for i := 0; i < n; i++ {
				vr += (float64(in[r*n+i]) - mu) * (float64(in[r*n+i]) - mu) / float64(n)
			}
			for i := 0; i < n; i++ {
				want := (float64(in[r*n+i])-mu)/math.Sqrt(vr+1e-5)*float64(w[i]) + float64(b[i])
				if math.Abs(float64(l[r*n+i])-want) > []float64{5e-6, 5e-4}[r] { // row 2: mean 5, spread 0.03
					t.Fatalf("layer norm n %d row %d: %v want %v", n, r, l[r*n+i], want)
				}
			}
		}
		if l[2*n] != 77 {
			t.Fatal("layer norm wrote past the end")
		}
		// NaN anywhere reaches every output that reads it
		p := rng.Intn(n)
		g, s, l = append(g[:0], x[:n]...), append(s[:0], x[:n]...), append(l[:0], x[:n]...)
		g[p], s[p], l[p] = nan32, nan32, nan32
		vecGelu(g)
		vecSoftmax(s, 0.25)
		vecLayerNorm(l, 1, n, w, b)
		for i := 0; i < n; i++ {
			if (g[i] != g[i]) != (i == p) || s[i] == s[i] || l[i] == l[i] {
				t.Fatalf("n %d, NaN at %d: gelu %v, softmax %v, layer norm %v", n, p, g, s, l)
			}
		}
	}
}

// TestVecMul: the product against a plain triple loop for every row and column remainder, strides wider than the
// matrix, inner dimensions beyond GV_DEPTH, adding and not adding; nothing outside the matrix is written; and a row
// gives the same bits whatever the number of rows (batched play-outs rely on it).
func TestVecMul(t *testing.T) {
	if !gonetVecBuilt {
		t.Skip("no vector maths on this architecture")
	}
	rng := rand.New(rand.NewSource(295))
	fill := func(n int) []float32 {
		x := make([]float32, n)
		for i := range x {
			x[i] = float32(rng.NormFloat64())
		}
		return x
	}
	for c := 0; c < 1500; c++ {
		m, k, n := 1+rng.Intn(20), 1+rng.Intn(70), 1+rng.Intn(80)
		if c%50 == 0 {
			k = 250 + rng.Intn(300)
		}
		ldo, lda, ldw := n+rng.Intn(3), k+rng.Intn(3), n+rng.Intn(3)
		a, w, out := fill(m*lda), fill(k*ldw), fill(m*ldo)
		old := append([]float32(nil), out...)
		accum := c%2 == 0
		// slices end exactly at the last element used
		vecMul(out[:(m-1)*ldo+n], ldo, a[:(m-1)*lda+k], lda, m, k, w[:(k-1)*ldw+n], ldw, n, accum)
		for r := 0; r < m; r++ {
			for j := 0; j < ldo; j++ {
				if j >= n {
					if out[r*ldo+j] != old[r*ldo+j] {
						t.Fatalf("m %d k %d n %d: wrote between rows", m, k, n)
					}
					continue
				}
				var want, size float64
				if accum {
					want = float64(old[r*ldo+j])
				}
				for q := 0; q < k; q++ {
					want += float64(a[r*lda+q]) * float64(w[q*ldw+j])
					size += math.Abs(float64(a[r*lda+q]) * float64(w[q*ldw+j]))
				}
				if math.Abs(float64(out[r*ldo+j])-want) > 1e-6*(size+1) {
					t.Fatalf("m %d k %d n %d accum %v at %d,%d: %v want %v", m, k, n, accum, r, j, out[r*ldo+j], want)
				}
			}
			one := append([]float32(nil), old[r*ldo:r*ldo+n]...)
			vecMul(one, n, a[r*lda:r*lda+k], lda, 1, k, w, ldw, n, accum)
			for j := range one {
				if one[j] != out[r*ldo+j] {
					t.Fatalf("row %d alone differs from the same row among %d", r, m)
				}
			}
		}
	}
}

// TestVecLogitGuard: a network that yields NaN still gives logit -30, as the scalar forward does.
func TestVecLogitGuard(t *testing.T) {
	p := loadParity(t)
	defer withImpl(t, GoNetCVec)()
	z := p.z["tok_f"].f
	keep := z[0]
	z[0] = nan32
	defer func() { z[0] = keep }()
	lg := make([]float32, p.O)
	p.runWant(&GoScratch{}, 0, WantLogits, lg)
	for j := 0; j < int(p.z["nopt"].i[0]); j++ {
		if lg[j] != -30 {
			t.Fatalf("option %d: logit %v from a NaN input, want -30", j, lg[j])
		}
	}
}

// TestVec512 (exp 303): the 512-bit product, GELU and softmax give the 256-bit code's bits at every size, touch nothing
// past the end, and hand NaN on.
func TestVec512(t *testing.T) {
	if !vecSet512(true) {
		t.Skip("no AVX-512 on this CPU")
	}
	defer vecSet512(false)
	rng := rand.New(rand.NewSource(303))
	vec := func(n int, scale float64) []float32 {
		x := make([]float32, n)
		for i := range x {
			x[i] = float32(rng.NormFloat64() * scale)
		}
		return x
	}
	same := func(what string, x []float32, f func([]float32)) {
		t.Helper()
		var out [2][]float32
		for k := range out {
			vecSet512(k == 1)
			out[k] = append([]float32(nil), x...)
			f(out[k])
		}
		for i := range x {
			a, b := out[0][i], out[1][i]
			if math.Float32bits(a) != math.Float32bits(b) && (a == a || b == b) {
				t.Fatalf("%s: entry %d is %v with 256 bits, %v with 512", what, i, a, b)
			}
		}
	}
	for n := 1; n <= 300; n++ {
		for _, scale := range []float64{0.1, 3, 60} {
			x := vec(n+20, scale)
			same("gelu", x, func(v []float32) { vecGelu(v[:n]) })
			same("softmax", x, func(v []float32) { vecSoftmax(v[:n], 0.25) })
			x[rng.Intn(n)] = nan32
			same("gelu nan", x, func(v []float32) { vecGelu(v[:n]) })
			same("softmax nan", x, func(v []float32) { vecSoftmax(v[:n], 0.25) })
		}
	}
	for i := 0; i < 4000; i++ {
		m, k, n := 1+rng.Intn(40), 1+rng.Intn(70), 1+rng.Intn(70)
		if i%50 == 0 {
			k, n = 250+rng.Intn(300), 1+rng.Intn(200) // past GV_DEPTH
		}
		lda, ldw, ldo := k+rng.Intn(9), n+rng.Intn(9), n+rng.Intn(9)
		a, w := vec(m*lda, 1), vec(k*ldw, 1)
		same("product", vec(m*ldo+20, 1), func(v []float32) { vecMul(v, ldo, a, lda, m, k, w, ldw, n, i%2 == 0) })
	}
}
