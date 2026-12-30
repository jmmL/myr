//go:build !(darwin && cgo) && !(cgo && openblas) && !kern

package organic

// gemm for gonet.go where Accelerate isn't available: the plain-Go one (gonet_gemm_plain.go).

func gemmNT(m, n, k int, a []float32, lda int, b []float32, ldb int, beta float32, c []float32, ldc int) {
	plainGemmNT(m, n, k, a, lda, b, ldb, beta, c, ldc)
}

func gemmNN(m, n, k int, a []float32, lda int, b []float32, ldb int, beta float32, c []float32, ldc int) {
	plainGemmNN(m, n, k, a, lda, b, ldb, beta, c, ldc)
}

// attnSegs: attention within each segment (exp 252; gonet_batch.go).
func attnSegs(qkv, out, att []float32, segs []int32, H, d int) { attnSegsGo(qkv, out, att, segs, H, d) }
