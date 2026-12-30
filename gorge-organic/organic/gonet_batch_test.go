package organic

// Exp 252: ForwardBatch against ForwardWant's Go path, row by row.
//   ORGW=/path/a6.orgw go test ./organic -run 'GoNetBatch' -bench 'GoNetBatch' -v

import (
	"math"
	"testing"
)

func (p parityCase) batchRow(r, want int, logits []float32) GoBatchRow {
	z, T, O := p.z, p.T, p.O
	br := GoBatchRow{TF: z["tok_f"].f[r*T*TokNF : (r+1)*T*TokNF], TI: z["tok_i"].i[r*T*TokNI : (r+1)*T*TokNI],
		NTok: int(z["ntok"].i[r]), GF: z["glo_f"].f[r*GloNF : (r+1)*GloNF], GI: z["glo_i"].i[r*GloNI : (r+1)*GloNI],
		OI: z["opt_i"].i[r*O*OptNI : (r+1)*O*OptNI], OF: z["opt_f"].f[r*O*OptNF : (r+1)*O*OptNF],
		NOpt: int(z["nopt"].i[r]), Want: want, Logits: logits}
	if d, ok := z["deck_i"]; ok {
		K := d.shape[1]
		br.DeckI, br.DeckN = d.i[r*K:(r+1)*K], z["deck_n"].f[r*K:(r+1)*K]
	}
	return br
}

// TestGoNetBatch: every parity position in one batch (mixed wants, then in a different order and split), against
// ForwardWant one at a time. Plain-Go gemm: bit-identical; the platform gemm: within float rounding, same argmax.
func TestGoNetBatch(t *testing.T) {
	p := loadParity(t)
	defer withImpl(t, GoNetGo)()
	for _, plain := range []bool{true, false} {
		old := gemmPlain
		gemmPlain = plain
		ref := make([][]float32, p.n)
		refV := make([]float32, p.n)
		sc := &GoScratch{}
		for r := 0; r < p.n; r++ {
			ref[r] = make([]float32, p.O)
			refV[r] = p.runWant(sc, r, WantBoth, ref[r])
		}
		bs := &GoBatchScratch{}
		for pass, order := range [][]int{seq(p.n), rev(p.n)} {
			for _, size := range []int{len(order), 7, 1} {
				var maxL, maxV float64
				for lo := 0; lo < len(order); lo += size {
					hi := min(lo+size, len(order))
					rows := make([]GoBatchRow, 0, hi-lo)
					for _, r := range order[lo:hi] {
						want := []int{WantBoth, WantValue, WantLogits}[(r+pass)%3]
						lg := make([]float32, p.O)
						for j := range lg {
							lg[j] = 99
						}
						rows = append(rows, p.batchRow(r, want, lg))
					}
					p.net.ForwardBatch(bs, rows)
					for i, r := range order[lo:hi] {
						br := &rows[i]
						if br.Want&WantValue != 0 {
							maxV = math.Max(maxV, math.Abs(float64(br.Value-refV[r])))
						} else if br.Value != 0 {
							t.Fatalf("row %d: value without WantValue", r)
						}
						no := br.NOpt
						for j := 0; j < p.O; j++ {
							switch {
							case br.Want&WantLogits != 0 && j < no:
								maxL = math.Max(maxL, math.Abs(float64(br.Logits[j]-ref[r][j])))
							case br.Logits[j] != 99:
								t.Fatalf("row %d: logit %d written (want %d, nopt %d)", r, j, br.Want, no)
							}
						}
						if br.Want&WantLogits != 0 && no > 1 && argmax(br.Logits[:no]) != argmax(ref[r][:no]) {
							t.Errorf("row %d: argmax flips", r)
						}
					}
				}
				t.Logf("plain %v order %d batch %d: max |logit| %.3g |value| %.3g", plain, pass, size, maxL, maxV)
				if plain && (maxL != 0 || maxV != 0) {
					t.Fatalf("plain gemm: batch differs from one at a time")
				}
				if maxL > 1e-4 || maxV > 1e-4 {
					t.Fatalf("batch differs beyond rounding")
				}
			}
		}
		gemmPlain = old
	}
}

func seq(n int) []int {
	s := make([]int, n)
	for i := range s {
		s[i] = i
	}
	return s
}

func rev(n int) []int {
	s := seq(n)
	for i, j := 0, n-1; i < j; i, j = i+1, j-1 {
		s[i], s[j] = s[j], s[i]
	}
	return s
}

func argmax(x []float32) int {
	b := 0
	for i := range x {
		if x[i] > x[b] {
			b = i
		}
	}
	return b
}

// BenchmarkGoNetBatch: positions per second one at a time (Go path, C path) and in batches of 16 and 64.
func BenchmarkGoNetBatch(b *testing.B) {
	p := loadParity(b)
	lg := make([]float32, p.O)
	for _, impl := range []struct {
		name string
		impl int
	}{{"one-go", GoNetGo}, {"one-c", GoNetC}} {
		b.Run(impl.name, func(b *testing.B) {
			restore := withImpl(b, impl.impl)
			defer restore()
			sc := &GoScratch{}
			for i := 0; i < b.N; i++ {
				p.runWant(sc, i%p.n, WantBoth, lg)
			}
		})
	}
	for _, size := range []int{16, 64} {
		b.Run("batch"+string(rune('0'+size/16)), func(b *testing.B) {
			bs := &GoBatchScratch{}
			rows := make([]GoBatchRow, 0, size)
			lgs := make([][]float32, size)
			for i := range lgs {
				lgs[i] = make([]float32, p.O)
			}
			for i := 0; i < b.N; i += size {
				rows = rows[:0]
				for j := 0; j < size; j++ {
					rows = append(rows, p.batchRow((i+j)%p.n, WantBoth, lgs[j]))
				}
				p.net.ForwardBatch(bs, rows)
			}
		})
	}
}

func (p parityCase) rowsSrc(logits, value []float32) *rowsSrc {
	z := p.z
	s := &rowsSrc{T: p.T, O: p.O, tf: z["tok_f"].f, gf: z["glo_f"].f, of: z["opt_f"].f, ti: z["tok_i"].i,
		gi: z["glo_i"].i, oi: z["opt_i"].i, ntok: z["ntok"].i, nopt: z["nopt"].i, logits: logits, value: value}
	if d, ok := z["deck_i"]; ok {
		s.deckK, s.deckI, s.deckN = d.shape[1], d.i, z["deck_n"].f
	}
	return s
}

// TestGoNetRows: ForwardRows (C batch when built, else ForwardBatch) against the one-at-a-time forward of the same
// implementation, mixed wants, untouched heads left alone. Loop paths: bit-identical; Accelerate: within rounding.
func TestGoNetRows(t *testing.T) {
	p := loadParity(t)
	for _, impl := range []int{GoNetGo, GoNetC, GoNetCLoop, GoNetCVec, GoNetCVecBlas} {
		restore := withImpl(t, impl)
		ref := make([]float32, p.n*p.O)
		refV := make([]float32, p.n)
		sc := &GoScratch{}
		for r := 0; r < p.n; r++ {
			refV[r] = p.runWant(sc, r, WantBoth, ref[r*p.O:(r+1)*p.O])
		}
		bs := &GoBatchScratch{}
		for _, size := range []int{p.n, 5, 1} {
			lg := make([]float32, p.n*p.O)
			val := make([]float32, p.n)
			for i := range lg {
				lg[i] = 99
			}
			for i := range val {
				val[i] = 99
			}
			src := p.rowsSrc(lg, val)
			order := rev(p.n)
			var maxL, maxV float64
			for lo := 0; lo < p.n; lo += size {
				hi := min(lo+size, p.n)
				var rows, want []int32
				for _, r := range order[lo:hi] {
					rows = append(rows, int32(r))
					want = append(want, int32([]int{WantBoth, WantValue, WantLogits}[r%3]))
				}
				p.net.ForwardRows(bs, src, rows, want)
			}
			for r := 0; r < p.n; r++ {
				w, no := []int{WantBoth, WantValue, WantLogits}[r%3], int(p.z["nopt"].i[r])
				if w&WantValue != 0 {
					maxV = math.Max(maxV, math.Abs(float64(val[r]-refV[r])))
				} else if val[r] != 99 {
					t.Fatalf("impl %d row %d: value written without WantValue", impl, r)
				}
				for j := 0; j < p.O; j++ {
					x := lg[r*p.O+j]
					if w&WantLogits != 0 && j < no {
						maxL = math.Max(maxL, math.Abs(float64(x-ref[r*p.O+j])))
					} else if x != 99 {
						t.Fatalf("impl %d row %d: logit %d written", impl, r, j)
					}
				}
				if w&WantLogits != 0 && no > 1 && argmax(lg[r*p.O:r*p.O+no]) != argmax(ref[r*p.O:r*p.O+no]) {
					t.Errorf("impl %d row %d: argmax flips", impl, r)
				}
			}
			t.Logf("impl %d batch %d: max |logit| %.3g |value| %.3g", impl, size, maxL, maxV)
			if impl == GoNetCVec && (maxL != 0 || maxV != 0) {
				t.Fatalf("vec: batch %d is not bit-identical to one at a time", size)
			}
			if maxL > 1e-4 || maxV > 1e-4 {
				t.Fatalf("impl %d: batch differs beyond rounding", impl)
			}
		}
		restore()
	}
}

// BenchmarkGoNetRows: positions per op through ForwardRows, batches of 64, per implementation.
func BenchmarkGoNetRows(b *testing.B) {
	p := loadParity(b)
	for _, impl := range []struct {
		name string
		impl int
	}{{"go", GoNetGo}, {"c", GoNetC}, {"cloop", GoNetCLoop}, {"vec", GoNetCVec}, {"vecblas", GoNetCVecBlas}} {
		for _, size := range []int{1, 16, 64} {
			b.Run(impl.name+"-"+itoa(size), func(b *testing.B) {
				restore := withImpl(b, impl.impl)
				defer restore()
				bs := &GoBatchScratch{}
				lg, val := make([]float32, p.n*p.O), make([]float32, p.n)
				src := p.rowsSrc(lg, val)
				rows, want := make([]int32, 0, size), make([]int32, 0, size)
				for i := 0; i < b.N; i += size {
					rows, want = rows[:0], want[:0]
					for j := 0; j < size; j++ {
						rows = append(rows, int32((i+j)%p.n))
						want = append(want, WantBoth)
					}
					p.net.ForwardRows(bs, src, rows, want)
				}
			})
		}
	}
}

func itoa(i int) string {
	if i < 10 {
		return string(rune('0' + i))
	}
	return itoa(i/10) + string(rune('0'+i%10))
}
