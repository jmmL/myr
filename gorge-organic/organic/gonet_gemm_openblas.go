//go:build cgo && openblas

package organic

// gemm on OpenBLAS (exp 085), for gonet.go on Linux boxes, where only the plain-Go gemm existed (~10x slower per
// position than Accelerate). Build with -tags openblas (Linux: libopenblas-dev; macOS: brew openblas, keg-only, so
// CGO_CFLAGS/CGO_LDFLAGS point at it). The caller already runs one gemm per goroutine, so OpenBLAS's own threads are
// set to 1 unless OPENBLAS_NUM_THREADS says otherwise.

/*
#cgo LDFLAGS: -lopenblas
#include <cblas.h>
void openblas_set_num_threads(int);
*/
import "C"

import (
	"os"
	"unsafe"
)

func init() {
	if os.Getenv("OPENBLAS_NUM_THREADS") == "" {
		C.openblas_set_num_threads(1)
	}
}

// gemmNT: C[m×n] = A[m×k] · B[n×k]ᵀ + beta·C (row-major, leading dimensions lda, ldb, ldc).
func gemmNT(m, n, k int, a []float32, lda int, b []float32, ldb int, beta float32, c []float32, ldc int) {
	if gemmPlain {
		plainGemmNT(m, n, k, a, lda, b, ldb, beta, c, ldc)
		return
	}
	C.cblas_sgemm(C.CblasRowMajor, C.CblasNoTrans, C.CblasTrans, C.blasint(m), C.blasint(n), C.blasint(k), 1,
		(*C.float)(unsafe.Pointer(&a[0])), C.blasint(lda), (*C.float)(unsafe.Pointer(&b[0])), C.blasint(ldb),
		C.float(beta), (*C.float)(unsafe.Pointer(&c[0])), C.blasint(ldc))
}

// gemmNN: C[m×n] = A[m×k] · B[k×n] + beta·C.
func gemmNN(m, n, k int, a []float32, lda int, b []float32, ldb int, beta float32, c []float32, ldc int) {
	if gemmPlain {
		plainGemmNN(m, n, k, a, lda, b, ldb, beta, c, ldc)
		return
	}
	C.cblas_sgemm(C.CblasRowMajor, C.CblasNoTrans, C.CblasNoTrans, C.blasint(m), C.blasint(n), C.blasint(k), 1,
		(*C.float)(unsafe.Pointer(&a[0])), C.blasint(lda), (*C.float)(unsafe.Pointer(&b[0])), C.blasint(ldb),
		C.float(beta), (*C.float)(unsafe.Pointer(&c[0])), C.blasint(ldc))
}

// attnSegs: attention within each segment (exp 252; gonet_batch.go).
func attnSegs(qkv, out, att []float32, segs []int32, H, d int) { attnSegsGo(qkv, out, att, segs, H, d) }
