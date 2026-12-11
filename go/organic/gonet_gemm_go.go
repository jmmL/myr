//go:build !(darwin && cgo) && !(cgo && openblas)

package organic

// gemm for gonet.go where Accelerate isn't available: the plain-Go one (gonet_gemm_plain.go).

func gemmNT(m, n, k int, a []float32, lda int, b []float32, ldb int, beta float32, c []float32, ldc int) {
	plainGemmNT(m, n, k, a, lda, b, ldb, beta, c, ldc)
}

func gemmNN(m, n, k int, a []float32, lda int, b []float32, ldb int, beta float32, c []float32, ldc int) {
	plainGemmNN(m, n, k, a, lda, b, ldb, beta, c, ldc)
}
