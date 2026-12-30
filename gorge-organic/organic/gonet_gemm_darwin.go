//go:build darwin && cgo && !openblas

package organic

// gemm on Apple's Accelerate (BLAS on the AMX/SME units), for gonet.go.
//
// Signals are blocked for the length of each call: on the Mac a signal delivered to a thread inside cblas_sgemm
// sometimes makes that call return wrong numbers (errors of order 1, not rounding). Go's runtime sends such signals
// itself (SIGURG for asynchronous preemption), which is how a5's value at an opening came out wrong about once in a
// few hundred openings at 8 cores (exp 090). Repro and measurements: mtg-rl tools/accelerate-signal/README.md
// (pure C, one thread, empty SIGUSR1 every 200 us: 982 wrong of 200,000 calls; blocked: 0 of 600,000; ~2% slower).
// Synchronous fault signals stay unblocked so a real fault inside the call still crashes loudly. Blocked signals
// are delivered when the call returns.

/*
#cgo LDFLAGS: -framework Accelerate
#cgo CFLAGS: -DACCELERATE_NEW_LAPACK
#include <Accelerate/Accelerate.h>
#include <pthread.h>
#include <signal.h>
#include <math.h>

static void sgemm_masked(enum CBLAS_TRANSPOSE tb, __LAPACK_int m, __LAPACK_int n, __LAPACK_int k,
		const float* a, __LAPACK_int lda, const float* b, __LAPACK_int ldb, float beta, float* c, __LAPACK_int ldc) {
	sigset_t all, old;
	sigfillset(&all);
	sigdelset(&all, SIGSEGV);
	sigdelset(&all, SIGBUS);
	sigdelset(&all, SIGFPE);
	sigdelset(&all, SIGILL);
	sigdelset(&all, SIGTRAP);
	pthread_sigmask(SIG_BLOCK, &all, &old);
	cblas_sgemm(CblasRowMajor, CblasNoTrans, tb, m, n, k, 1, a, lda, b, ldb, beta, c, ldc);
	pthread_sigmask(SIG_SETMASK, &old, 0);
}
// exp 252: multi-head attention within each (start, length) segment of stacked trunk rows, as attnSegsGo, in one
// cgo call with signals blocked once (not twice per product).
static void attn_segs(const float* qkv, float* out, float* att, const int* segs, int nseg, int H, int d) {
	sigset_t all, old;
	sigfillset(&all);
	sigdelset(&all, SIGSEGV);
	sigdelset(&all, SIGBUS);
	sigdelset(&all, SIGFPE);
	sigdelset(&all, SIGILL);
	sigdelset(&all, SIGTRAP);
	pthread_sigmask(SIG_BLOCK, &all, &old);
	int dh = d / H;
	float scale = (float)(1.0 / sqrt((double)dh));
	for (int s = 0; s < nseg; s++) {
		int o = segs[2*s], T1 = segs[2*s+1];
		for (int hd = 0; hd < H; hd++) {
			const float* q = qkv + (long)o*3*d + hd*dh;
			const float* k = q + d;
			const float* v = q + 2*d;
			cblas_sgemm(CblasRowMajor, CblasNoTrans, CblasTrans, T1, T1, dh, 1, q, 3*d, k, 3*d, 0, att, T1);
			for (int r = 0; r < T1; r++) {
				float* a = att + (long)r*T1;
				float mx = -INFINITY;
				for (int i = 0; i < T1; i++) {
					a[i] *= scale;
					if (a[i] > mx) mx = a[i];
				}
				float sum = 0;
				for (int i = 0; i < T1; i++) {
					a[i] = (float)exp((double)(a[i] - mx));
					sum += a[i];
				}
				for (int i = 0; i < T1; i++) a[i] /= sum;
			}
			cblas_sgemm(CblasRowMajor, CblasNoTrans, CblasNoTrans, T1, dh, T1, 1, att, T1, v, 3*d, 0,
				out + (long)o*d + hd*dh, d);
		}
	}
	pthread_sigmask(SIG_SETMASK, &old, 0);
}
*/
import "C"

import "unsafe"

// gemmNT: C[m×n] = A[m×k] · B[n×k]ᵀ + beta·C (row-major, leading dimensions lda, ldb, ldc).
func gemmNT(m, n, k int, a []float32, lda int, b []float32, ldb int, beta float32, c []float32, ldc int) {
	if gemmPlain {
		plainGemmNT(m, n, k, a, lda, b, ldb, beta, c, ldc)
		return
	}
	C.sgemm_masked(C.CblasTrans, C.__LAPACK_int(m), C.__LAPACK_int(n), C.__LAPACK_int(k),
		(*C.float)(unsafe.Pointer(&a[0])), C.__LAPACK_int(lda), (*C.float)(unsafe.Pointer(&b[0])), C.__LAPACK_int(ldb),
		C.float(beta), (*C.float)(unsafe.Pointer(&c[0])), C.__LAPACK_int(ldc))
}

// gemmNN: C[m×n] = A[m×k] · B[k×n] + beta·C.
func gemmNN(m, n, k int, a []float32, lda int, b []float32, ldb int, beta float32, c []float32, ldc int) {
	if gemmPlain {
		plainGemmNN(m, n, k, a, lda, b, ldb, beta, c, ldc)
		return
	}
	C.sgemm_masked(C.CblasNoTrans, C.__LAPACK_int(m), C.__LAPACK_int(n), C.__LAPACK_int(k),
		(*C.float)(unsafe.Pointer(&a[0])), C.__LAPACK_int(lda), (*C.float)(unsafe.Pointer(&b[0])), C.__LAPACK_int(ldb),
		C.float(beta), (*C.float)(unsafe.Pointer(&c[0])), C.__LAPACK_int(ldc))
}

func attnSegs(qkv, out, att []float32, segs []int32, H, d int) {
	if gemmPlain || len(segs) == 0 {
		attnSegsGo(qkv, out, att, segs, H, d)
		return
	}
	C.attn_segs((*C.float)(unsafe.Pointer(&qkv[0])), (*C.float)(unsafe.Pointer(&out[0])), (*C.float)(unsafe.Pointer(&att[0])),
		(*C.int)(unsafe.Pointer(&segs[0])), C.int(len(segs)/2), C.int(H), C.int(d))
}
