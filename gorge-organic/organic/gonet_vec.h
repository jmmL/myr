// Experiment 295: explicit vector maths for the C forward (gonet_c.h, gonet_rows.h), used by the modes GONET_VEC and
// GONET_VBLAS only; the older modes keep their arithmetic untouched.
//
// Why: on Linux most of the forward's time was scalar maths (expf in the softmax, erf32 in the GELU, the layer norm in
// double) and per-call packing in OpenBLAS, whose products here are a few dozen rows. The compiler vectorises neither
// the reductions nor the clamps without -ffast-math, and -ffast-math deletes the NaN guard on the logits. So the
// vectors are spelled out: AVX2+FMA on x86-64 (gonet_c.go builds for x86-64-v3), NEON on arm64. Every multiply-add is
// an explicit fused one, so the result does not depend on the compiler's contraction setting.
// Differences from the scalar path: layer norm in float instead of double, expf by a polynomial (within 2 ulp),
// sums in another order. NaN in gives NaN out everywhere (TestVecMaths), so the callers' guards still see it.
#include <math.h>
#include <stdint.h>
#include <string.h>

#if defined(__AVX2__) && defined(__FMA__)
#include <immintrin.h>
#define GONET_HAVE_VEC 1
#define GV_N 8 // floats per vector
#define GV_K 2 // vectors per 16-column block of the product
typedef __m256 gv;
static inline gv gv_ld(const float* p) { return _mm256_loadu_ps(p); }
static inline void gv_st(float* p, gv v) { _mm256_storeu_ps(p, v); }
static inline gv gv_set(float x) { return _mm256_set1_ps(x); }
static inline gv gv_add(gv a, gv b) { return _mm256_add_ps(a, b); }
static inline gv gv_sub(gv a, gv b) { return _mm256_sub_ps(a, b); }
static inline gv gv_mul(gv a, gv b) { return _mm256_mul_ps(a, b); }
static inline gv gv_div(gv a, gv b) { return _mm256_div_ps(a, b); }
static inline gv gv_fma(gv a, gv b, gv c) { return _mm256_fmadd_ps(a, b, c); }   // a*b + c
static inline gv gv_fnma(gv a, gv b, gv c) { return _mm256_fnmadd_ps(a, b, c); } // c - a*b
static inline gv gv_fmas(gv a, float x, gv c) { return _mm256_fmadd_ps(a, _mm256_set1_ps(x), c); }
// min/max against a bound: vminps/vmaxps return their second operand when either is NaN, so the data goes second
static inline gv gv_min(gv bound, gv x) { return _mm256_min_ps(bound, x); }
static inline gv gv_max(gv bound, gv x) { return _mm256_max_ps(bound, x); }
// 2^n for the integer n held in the low bits of z = n + 12582912.0f (gv_exp)
static inline gv gv_pow2(gv z) {
	__m256i n = _mm256_sub_epi32(_mm256_castps_si256(z), _mm256_set1_epi32(0x4B400000 - 127));
	return _mm256_castsi256_ps(_mm256_slli_epi32(n, 23));
}
#elif defined(__aarch64__) && defined(__ARM_NEON)
#include <arm_neon.h>
#define GONET_HAVE_VEC 1
#define GV_N 4
#define GV_K 4
typedef float32x4_t gv;
static inline gv gv_ld(const float* p) { return vld1q_f32(p); }
static inline void gv_st(float* p, gv v) { vst1q_f32(p, v); }
static inline gv gv_set(float x) { return vdupq_n_f32(x); }
static inline gv gv_add(gv a, gv b) { return vaddq_f32(a, b); }
static inline gv gv_sub(gv a, gv b) { return vsubq_f32(a, b); }
static inline gv gv_mul(gv a, gv b) { return vmulq_f32(a, b); }
static inline gv gv_div(gv a, gv b) { return vdivq_f32(a, b); }
static inline gv gv_fma(gv a, gv b, gv c) { return vfmaq_f32(c, a, b); }
static inline gv gv_fnma(gv a, gv b, gv c) { return vfmsq_f32(c, a, b); }
static inline gv gv_fmas(gv a, float x, gv c) { return vfmaq_n_f32(c, a, x); }
static inline gv gv_min(gv bound, gv x) { return vminq_f32(bound, x); } // FMIN/FMAX pass NaN on
static inline gv gv_max(gv bound, gv x) { return vmaxq_f32(bound, x); }
static inline gv gv_pow2(gv z) {
	int32x4_t n = vsubq_s32(vreinterpretq_s32_f32(z), vdupq_n_s32(0x4B400000 - 127));
	return vreinterpretq_f32_s32(vshlq_n_s32(n, 23));
}
#elif defined(__wasm_simd128__)
#include <wasm_simd128.h>
#define GONET_HAVE_VEC 1
#define GV_N 4
#define GV_K 4
typedef v128_t gv;
static inline gv gv_ld(const float* p) { return wasm_v128_load(p); }
static inline void gv_st(float* p, gv v) { wasm_v128_store(p, v); }
static inline gv gv_set(float x) { return wasm_f32x4_splat(x); }
static inline gv gv_add(gv a, gv b) { return wasm_f32x4_add(a, b); }
static inline gv gv_sub(gv a, gv b) { return wasm_f32x4_sub(a, b); }
static inline gv gv_mul(gv a, gv b) { return wasm_f32x4_mul(a, b); }
static inline gv gv_div(gv a, gv b) { return wasm_f32x4_div(a, b); }
static inline gv gv_fma(gv a, gv b, gv c) { return wasm_f32x4_add(wasm_f32x4_mul(a, b), c); }
static inline gv gv_fnma(gv a, gv b, gv c) { return wasm_f32x4_sub(c, wasm_f32x4_mul(a, b)); }
static inline gv gv_fmas(gv a, float x, gv c) { return gv_fma(a, gv_set(x), c); }
static inline gv gv_min(gv bound, gv x) { return wasm_f32x4_min(bound, x); }
static inline gv gv_max(gv bound, gv x) { return wasm_f32x4_max(bound, x); }
static inline gv gv_pow2(gv z) { return wasm_i32x4_shl(wasm_i32x4_sub(z, wasm_i32x4_splat(0x4B400000 - 127)), 23); }
#endif

#ifdef GONET_HAVE_VEC
#define GV_COLS (GV_N * GV_K) // 16: columns per block of the product
#define GV_ROWS 6             // rows per block: 6 x 2 AVX2 (12 of 16 registers), 6 x 4 NEON (24 of 32)
#define GV_DEPTH 256          // longest inner dimension per pass of the partial-column block's stack buffer

static inline float gv_sum(gv v) {
	float t[GV_N], s = 0;
	gv_st(t, v);
	for (int i = 0; i < GV_N; i++) s += t[i];
	return s;
}

// exp(x) for x <= 88 (the softmax passes x <= 0); below -87.3 it returns exp(-87.3) = 1.2e-38. Cephes expf: x = n ln2 + r.
static inline gv gv_exp(gv x) {
	x = gv_max(gv_set(-87.3f), x);
	const gv magic = gv_set(12582912.0f); // 1.5 * 2^23: adding it rounds to an integer kept in the low bits
	gv z = gv_fma(x, gv_set(1.44269504088896341f), magic);
	gv n = gv_sub(z, magic);
	gv r = gv_fnma(n, gv_set(0.693359375f), x);
	r = gv_fnma(n, gv_set(-2.12194440e-4f), r);
	gv p = gv_set(1.9875691500e-4f);
	p = gv_fma(p, r, gv_set(1.3981999507e-3f));
	p = gv_fma(p, r, gv_set(8.3334519073e-3f));
	p = gv_fma(p, r, gv_set(4.1665795894e-2f));
	p = gv_fma(p, r, gv_set(1.6666665459e-1f));
	p = gv_fma(p, r, gv_set(5.0000001201e-1f));
	p = gv_fma(gv_mul(p, r), r, r);
	return gv_mul(gv_add(p, gv_set(1)), gv_pow2(z));
}

// 0.5 x (1 + erf(x / sqrt 2)), erf by gn_erf32's rational polynomial
static inline gv gv_gelu1(gv v) {
	gv x = gv_mul(v, gv_set(0.70710678118654752f));
	x = gv_max(gv_set(-4), gv_min(gv_set(4), x));
	gv x2 = gv_mul(x, x);
	gv p = gv_fma(x2, gv_set(-2.72614225801306e-10f), gv_set(2.77068142495902e-08f));
	p = gv_fma(x2, p, gv_set(-2.10102402082508e-06f));
	p = gv_fma(x2, p, gv_set(-5.69250639462346e-05f));
	p = gv_fma(x2, p, gv_set(-7.34990630326855e-04f));
	p = gv_fma(x2, p, gv_set(-2.95459980854025e-03f));
	p = gv_fma(x2, p, gv_set(-1.60960333262415e-02f));
	p = gv_mul(x, p);
	gv q = gv_fma(x2, gv_set(-1.45660718464996e-05f), gv_set(-2.13374055278905e-04f));
	q = gv_fma(x2, q, gv_set(-1.68282697438203e-03f));
	q = gv_fma(x2, q, gv_set(-7.37332916720468e-03f));
	q = gv_fma(x2, q, gv_set(-1.42647390514189e-02f));
	return gv_mul(gv_mul(gv_set(0.5f), v), gv_add(gv_set(1), gv_div(p, q)));
}

#include "gonet_512.h"

// gz_set: turn the 512-bit code on or off for this copy of the forward; returns whether it is on now.
static int gz_set(int on) {
#ifdef GONET_HAVE_512
	gz_on = on && gz_supported();
	return gz_on;
#else
	return 0;
#endif
}

static void gn_vgelu(float* x, int n) {
#ifdef GONET_HAVE_512
	if (gz_on) {
		gz_gelu(x, n);
		return;
	}
#endif
	int i = 0;
	for (; i + GV_N <= n; i += GV_N) gv_st(x + i, gv_gelu1(gv_ld(x + i)));
	if (i < n) {
		float t[GV_N] = {0};
		memcpy(t, x + i, sizeof(float) * (n - i));
		gv_st(t, gv_gelu1(gv_ld(t)));
		memcpy(x + i, t, sizeof(float) * (n - i));
	}
}

static float gn_vdot(const float* a, const float* b, int n) {
	gv s = gv_set(0);
	int i = 0;
	for (; i + GV_N <= n; i += GV_N) s = gv_fma(gv_ld(a + i), gv_ld(b + i), s);
	float r = gv_sum(s);
	for (; i < n; i++) r += a[i] * b[i];
	return r;
}

static void gn_vlayernorm(float* x, int m, int d, const float* w, const float* b) {
	int dv = d - d % GV_N;
	for (int r = 0; r < m; r++) {
		float* v = x + (size_t)r * d;
		gv s = gv_set(0);
		for (int i = 0; i < dv; i += GV_N) s = gv_add(s, gv_ld(v + i));
		float mu = gv_sum(s);
		for (int i = dv; i < d; i++) mu += v[i];
		mu /= (float)d;
		gv vm = gv_set(mu);
		s = gv_set(0);
		for (int i = 0; i < dv; i += GV_N) { gv e = gv_sub(gv_ld(v + i), vm); s = gv_fma(e, e, s); }
		float vr = gv_sum(s);
		for (int i = dv; i < d; i++) { float e = v[i] - mu; vr += e * e; }
		float inv = 1 / sqrtf(vr / (float)d + 1e-5f);
		gv vi = gv_set(inv);
		for (int i = 0; i < dv; i += GV_N)
			gv_st(v + i, gv_fma(gv_mul(gv_sub(gv_ld(v + i), vm), vi), gv_ld(w + i), gv_ld(b + i)));
		for (int i = dv; i < d; i++) v[i] = (v[i] - mu) * inv * w[i] + b[i];
	}
}

// softmax(a * scale) in place over n >= 1 entries. The last partial vector goes through t, padded with -inf (whose
// weight is then set to exactly 0).
static void gn_vsoftmax(float* a, int n, float scale) {
#ifdef GONET_HAVE_512
	if (gz_on && n <= GZ_SOFT) {
		gz_softmax(a, n, scale);
		return;
	}
#endif
	int nv = n - n % GV_N, rest = n - nv;
	float t[GV_N];
	gv vs = gv_set(scale), mx = gv_set(-INFINITY);
	for (int i = 0; i < nv; i += GV_N) {
		gv v = gv_mul(gv_ld(a + i), vs);
		gv_st(a + i, v);
		mx = gv_max(v, mx);
	}
	if (rest) {
		for (int i = 0; i < GV_N; i++) t[i] = i < rest ? a[nv + i] * scale : -INFINITY;
		mx = gv_max(gv_ld(t), mx);
	}
	float m[GV_N], top = -INFINITY;
	gv_st(m, mx);
	for (int i = 0; i < GV_N; i++) if (m[i] > top) top = m[i];
	gv vt = gv_set(top), s = gv_set(0);
	for (int i = 0; i < nv; i += GV_N) {
		gv e = gv_exp(gv_sub(gv_ld(a + i), vt));
		gv_st(a + i, e);
		s = gv_add(s, e);
	}
	float sum = gv_sum(s);
	if (rest) {
		gv_st(t, gv_exp(gv_sub(gv_ld(t), vt)));
		for (int i = 0; i < rest; i++) sum += t[i];
	}
	gv vsum = gv_set(sum);
	for (int i = 0; i < nv; i += GV_N) gv_st(a + i, gv_div(gv_ld(a + i), vsum));
	for (int i = 0; i < rest; i++) a[nv + i] = t[i] / sum;
}

// One block of the product: out[R x 16] (+)= A[R x k] . W[k x 16], the accumulators held in registers.
static inline __attribute__((always_inline)) void gv_block(int R, float* out, size_t ldo, const float* A, size_t lda,
                                                           int k, const float* W, size_t ldw, int accum) {
	gv c[GV_ROWS][GV_K];
	for (int r = 0; r < R; r++)
		for (int j = 0; j < GV_K; j++) c[r][j] = accum ? gv_ld(out + r * ldo + j * GV_N) : gv_set(0);
	for (int t = 0; t < k; t++) {
		const float* wt = W + (size_t)t * ldw;
		gv w[GV_K];
		for (int j = 0; j < GV_K; j++) w[j] = gv_ld(wt + j * GV_N);
		for (int r = 0; r < R; r++) {
			float x = A[r * lda + t];
			for (int j = 0; j < GV_K; j++) c[r][j] = gv_fmas(w[j], x, c[r][j]);
		}
	}
	for (int r = 0; r < R; r++)
		for (int j = 0; j < GV_K; j++) gv_st(out + r * ldo + j * GV_N, c[r][j]);
}

static void gv_blocks(int R, float* out, size_t ldo, const float* A, size_t lda, int k, const float* W, size_t ldw, int accum) {
	switch (R) { // a constant row count per case, so each compiles to its own unrolled loop
	case 6: gv_block(6, out, ldo, A, lda, k, W, ldw, accum); break;
	case 5: gv_block(5, out, ldo, A, lda, k, W, ldw, accum); break;
	case 4: gv_block(4, out, ldo, A, lda, k, W, ldw, accum); break;
	case 3: gv_block(3, out, ldo, A, lda, k, W, ldw, accum); break;
	case 2: gv_block(2, out, ldo, A, lda, k, W, ldw, accum); break;
	case 1: gv_block(1, out, ldo, A, lda, k, W, ldw, accum); break;
	}
}

// out[m x n] (+)= A[m x k] . W[k x n] with row strides ldo, lda, ldw. No packing: these products are small enough to
// stay in cache. A row's result does not depend on how many rows are multiplied together, so batches match singles.
static void gn_vmul(float* out, size_t ldo, const float* A, size_t lda, int m, int k, const float* W, size_t ldw, int n, int accum) {
#ifdef GONET_HAVE_512
	if (gz_on) {
		gz_mul(out, ldo, A, lda, m, k, W, ldw, n, accum);
		return;
	}
#endif
	int j = 0;
	for (; j + GV_COLS <= n; j += GV_COLS)
		for (int r = 0; r < m; r += GV_ROWS)
			gv_blocks(m - r < GV_ROWS ? m - r : GV_ROWS, out + r * ldo + j, ldo, A + r * lda, lda, k, W + j, ldw, accum);
	if (j == n) return;
	// the last n % 16 columns: W's columns copied to a zero-padded 16-wide strip, GV_DEPTH of its rows at a time
	int nj = n - j;
	float strip[GV_DEPTH * GV_COLS], o[GV_ROWS * GV_COLS];
	for (int k0 = 0; k0 == 0 || k0 < k; k0 += GV_DEPTH) {
		int kk = k - k0 < GV_DEPTH ? k - k0 : GV_DEPTH, acc = accum || k0 > 0;
		for (int t = 0; t < kk; t++) {
			memcpy(strip + t * GV_COLS, W + (size_t)(k0 + t) * ldw + j, sizeof(float) * nj);
			memset(strip + t * GV_COLS + nj, 0, sizeof(float) * (GV_COLS - nj));
		}
		for (int r = 0; r < m; r += GV_ROWS) {
			int R = m - r < GV_ROWS ? m - r : GV_ROWS;
			if (acc) {
				memset(o, 0, sizeof(o));
				for (int i = 0; i < R; i++) memcpy(o + i * GV_COLS, out + (r + i) * ldo + j, sizeof(float) * nj);
			}
			gv_blocks(R, o, GV_COLS, A + r * lda + k0, lda, kk, strip, GV_COLS, acc);
			for (int i = 0; i < R; i++) memcpy(out + (r + i) * ldo + j, o + i * GV_COLS, sizeof(float) * nj);
		}
	}
}

// Attention scores att[T x T] = Q[T x dh] . K[T x dh]^T (strides ld), through K transposed into kt[dh x T].
static void gn_vscores(float* att, const float* q, const float* k, int T, int dh, size_t ld, float* kt) {
	for (int c = 0; c < T; c++)
		for (int t = 0; t < dh; t++) kt[(size_t)t * T + c] = k[c * ld + t];
	gn_vmul(att, T, q, ld, T, dh, kt, T, T, 0);
}
#else
static int gz_set(int on) { return 0; }
#endif // GONET_HAVE_VEC
