//go:build cgo

package organic

// Exp 295: Go entry points to gonet_vec.h's vector maths, for gonet_vec_test.go (a _test.go file cannot use cgo).

/*
#cgo CFLAGS: -O3
#cgo linux LDFLAGS: -lm
#cgo linux,amd64 CFLAGS: -march=x86-64-v3
#include "gonet_vec.h"
#ifdef GONET_HAVE_VEC
enum { GV_HAVE = 1 };
static void gv_test_exp(float* x, int n) {
	float t[GV_N] = {0};
	for (int i = 0; i < n; i++) { t[0] = x[i]; gv_st(t, gv_exp(gv_ld(t))); x[i] = t[0]; }
}
#else
enum { GV_HAVE = 0 };
static void gv_test_exp(float* x, int n) {}
static void gn_vgelu(float* x, int n) {}
static void gn_vsoftmax(float* a, int n, float scale) {}
static void gn_vlayernorm(float* x, int m, int d, const float* w, const float* b) {}
static void gn_vmul(float* out, size_t ldo, const float* A, size_t lda, int m, int k, const float* W, size_t ldw, int n, int accum) {}
#endif
*/
import "C"

const gonetVecBuilt = C.GV_HAVE == 1

// vecSet512 turns gonet_512.h on or off for this file's copy of the maths; false if the CPU lacks it.
func vecSet512(on bool) bool {
	v := C.int(0)
	if on {
		v = 1
	}
	return C.gz_set(v) != 0
}

func vecExp(x []float32)                    { C.gv_test_exp(f32p(x), C.int(len(x))) }
func vecGelu(x []float32)                   { C.gn_vgelu(f32p(x), C.int(len(x))) }
func vecSoftmax(x []float32, scale float32) { C.gn_vsoftmax(f32p(x), C.int(len(x)), C.float(scale)) }
func vecLayerNorm(x []float32, m, d int, w, b []float32) {
	C.gn_vlayernorm(f32p(x), C.int(m), C.int(d), f32p(w), f32p(b))
}

// vecMul: out[m x n] (+)= a[m x k] . w[k x n], row strides ldo, lda, ldw.
func vecMul(out []float32, ldo int, a []float32, lda, m, k int, w []float32, ldw, n int, accum bool) {
	acc := C.int(0)
	if accum {
		acc = 1
	}
	C.gn_vmul(f32p(out), C.size_t(ldo), f32p(a), C.size_t(lda), C.int(m), C.int(k), f32p(w), C.size_t(ldw), C.int(n), acc)
}
