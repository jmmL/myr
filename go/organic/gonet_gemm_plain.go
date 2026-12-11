package organic

// Plain-Go gemm: the only one where Accelerate isn't available (correct, not fast), and on darwin the one tests
// select with gemmPlain.

// gemmPlain (tests, exp 071): use the plain-Go gemm on darwin too. Accelerate's sgemm is not bit-reproducible when
// several goroutines call it at once (the last bits of a3's logits and value change from run to run with play-out
// workers answering in parallel, also with Accelerate's own threading off); the plain-Go gemm is. Set before an Env
// starts, never while one runs.
var gemmPlain bool

// plainGemmNT: C[m×n] = A[m×k] · B[n×k]ᵀ + beta·C (row-major, leading dimensions lda, ldb, ldc).
func plainGemmNT(m, n, k int, a []float32, lda int, b []float32, ldb int, beta float32, c []float32, ldc int) {
	for i := 0; i < m; i++ {
		ar := a[i*lda : i*lda+k]
		for j := 0; j < n; j++ {
			br := b[j*ldb : j*ldb+k]
			var s float32
			for t := range ar {
				s += ar[t] * br[t]
			}
			c[i*ldc+j] = beta*c[i*ldc+j] + s
		}
	}
}

// plainGemmNN: C[m×n] = A[m×k] · B[k×n] + beta·C.
func plainGemmNN(m, n, k int, a []float32, lda int, b []float32, ldb int, beta float32, c []float32, ldc int) {
	for i := 0; i < m; i++ {
		cr := c[i*ldc : i*ldc+n]
		for j := range cr {
			cr[j] *= beta
		}
		for t := 0; t < k; t++ {
			av := a[i*lda+t]
			br := b[t*ldb : t*ldb+n]
			for j := range cr {
				cr[j] += av * br[j]
			}
		}
	}
}
