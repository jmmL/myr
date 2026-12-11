//go:build darwin && cgo && !openblas

package organic

// gemm on Apple's Accelerate (BLAS on the AMX units), for gonet.go.

/*
#cgo LDFLAGS: -framework Accelerate
#cgo CFLAGS: -DACCELERATE_NEW_LAPACK
#include <Accelerate/Accelerate.h>
*/
import "C"

import "unsafe"

// gemmNT: C[m×n] = A[m×k] · B[n×k]ᵀ + beta·C (row-major, leading dimensions lda, ldb, ldc).
func gemmNT(m, n, k int, a []float32, lda int, b []float32, ldb int, beta float32, c []float32, ldc int) {
	if gemmPlain {
		plainGemmNT(m, n, k, a, lda, b, ldb, beta, c, ldc)
		return
	}
	C.cblas_sgemm(C.CblasRowMajor, C.CblasNoTrans, C.CblasTrans, C.__LAPACK_int(m), C.__LAPACK_int(n), C.__LAPACK_int(k), 1,
		(*C.float)(unsafe.Pointer(&a[0])), C.__LAPACK_int(lda), (*C.float)(unsafe.Pointer(&b[0])), C.__LAPACK_int(ldb),
		C.float(beta), (*C.float)(unsafe.Pointer(&c[0])), C.__LAPACK_int(ldc))
}

// gemmNN: C[m×n] = A[m×k] · B[k×n] + beta·C.
func gemmNN(m, n, k int, a []float32, lda int, b []float32, ldb int, beta float32, c []float32, ldc int) {
	if gemmPlain {
		plainGemmNN(m, n, k, a, lda, b, ldb, beta, c, ldc)
		return
	}
	C.cblas_sgemm(C.CblasRowMajor, C.CblasNoTrans, C.CblasNoTrans, C.__LAPACK_int(m), C.__LAPACK_int(n), C.__LAPACK_int(k), 1,
		(*C.float)(unsafe.Pointer(&a[0])), C.__LAPACK_int(lda), (*C.float)(unsafe.Pointer(&b[0])), C.__LAPACK_int(ldb),
		C.float(beta), (*C.float)(unsafe.Pointer(&c[0])), C.__LAPACK_int(ldc))
}
