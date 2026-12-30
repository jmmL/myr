// Experiment 303: gonet_vec.h's products, GELU and softmax on 512-bit vectors, ORGANIC_AVX512=1 (off by default).
//
// The bits are those of the 256-bit code: a product's entry is the same chain of fused multiply-adds whatever block it
// is computed in, GELU and exp treat each entry alone, and the softmax adds its weights in the same order (8 running
// sums, then the last n % 8 entries one by one). So a run may switch it on or off without changing a game (TestVec512).
// Layer norm stays on 256 bits: its sums would need the same care for little gain.
// Every function carries its own target attribute; the rest of the file stays x86-64-v3, so the library still runs on
// a CPU without AVX-512 (gz_on is set only where gz_supported says so).
#if defined(__x86_64__) && defined(GONET_HAVE_VEC)
#define GONET_HAVE_512 1
#define GZ_TARGET __attribute__((target("avx512f")))
#define GZ_INLINE static inline __attribute__((always_inline, target("avx512f")))
#define GZ_ROWS 12 // rows per block of the product: 12 x 2 vectors, 24 of 32 registers

static int gz_on = 0;

// The CPU has AVX-512F and the system saves its registers.
static int gz_supported(void) {
	__builtin_cpu_init();
	return __builtin_cpu_supports("avx512f") != 0;
}

GZ_INLINE __mmask16 gz_first(int n) { return n >= 16 ? 0xFFFF : (__mmask16)((1u << n) - 1); }

// gv_exp's steps, 16 at a time
GZ_INLINE __m512 gz_exp(__m512 x) {
	x = _mm512_max_ps(_mm512_set1_ps(-87.3f), x);
	const __m512 magic = _mm512_set1_ps(12582912.0f);
	__m512 z = _mm512_fmadd_ps(x, _mm512_set1_ps(1.44269504088896341f), magic);
	__m512 n = _mm512_sub_ps(z, magic);
	__m512 r = _mm512_fnmadd_ps(n, _mm512_set1_ps(0.693359375f), x);
	r = _mm512_fnmadd_ps(n, _mm512_set1_ps(-2.12194440e-4f), r);
	__m512 p = _mm512_set1_ps(1.9875691500e-4f);
	p = _mm512_fmadd_ps(p, r, _mm512_set1_ps(1.3981999507e-3f));
	p = _mm512_fmadd_ps(p, r, _mm512_set1_ps(8.3334519073e-3f));
	p = _mm512_fmadd_ps(p, r, _mm512_set1_ps(4.1665795894e-2f));
	p = _mm512_fmadd_ps(p, r, _mm512_set1_ps(1.6666665459e-1f));
	p = _mm512_fmadd_ps(p, r, _mm512_set1_ps(5.0000001201e-1f));
	p = _mm512_fmadd_ps(_mm512_mul_ps(p, r), r, r);
	__m512i e = _mm512_sub_epi32(_mm512_castps_si512(z), _mm512_set1_epi32(0x4B400000 - 127));
	return _mm512_mul_ps(_mm512_add_ps(p, _mm512_set1_ps(1)), _mm512_castsi512_ps(_mm512_slli_epi32(e, 23)));
}

// gv_gelu1's steps
GZ_TARGET static void gz_gelu(float* f, int n) {
	for (int i = 0; i < n; i += 16) {
		__mmask16 m = gz_first(n - i);
		__m512 v = _mm512_maskz_loadu_ps(m, f + i);
		__m512 x = _mm512_mul_ps(v, _mm512_set1_ps(0.70710678118654752f));
		x = _mm512_max_ps(_mm512_set1_ps(-4), _mm512_min_ps(_mm512_set1_ps(4), x));
		__m512 x2 = _mm512_mul_ps(x, x);
		__m512 p = _mm512_fmadd_ps(x2, _mm512_set1_ps(-2.72614225801306e-10f), _mm512_set1_ps(2.77068142495902e-08f));
		p = _mm512_fmadd_ps(x2, p, _mm512_set1_ps(-2.10102402082508e-06f));
		p = _mm512_fmadd_ps(x2, p, _mm512_set1_ps(-5.69250639462346e-05f));
		p = _mm512_fmadd_ps(x2, p, _mm512_set1_ps(-7.34990630326855e-04f));
		p = _mm512_fmadd_ps(x2, p, _mm512_set1_ps(-2.95459980854025e-03f));
		p = _mm512_fmadd_ps(x2, p, _mm512_set1_ps(-1.60960333262415e-02f));
		p = _mm512_mul_ps(x, p);
		__m512 q = _mm512_fmadd_ps(x2, _mm512_set1_ps(-1.45660718464996e-05f), _mm512_set1_ps(-2.13374055278905e-04f));
		q = _mm512_fmadd_ps(x2, q, _mm512_set1_ps(-1.68282697438203e-03f));
		q = _mm512_fmadd_ps(x2, q, _mm512_set1_ps(-7.37332916720468e-03f));
		q = _mm512_fmadd_ps(x2, q, _mm512_set1_ps(-1.42647390514189e-02f));
		_mm512_mask_storeu_ps(f + i, m, _mm512_mul_ps(_mm512_mul_ps(_mm512_set1_ps(0.5f), v),
			_mm512_add_ps(_mm512_set1_ps(1), _mm512_div_ps(p, q))));
	}
}

// The first n < 16 lanes, in exact pieces. A masked store would do, but the next row's first load overlaps its unwritten
// lanes, and the core then waits for the store to finish: a quarter of the softmax's time.
GZ_INLINE void gz_tail(float* p, __m512 v, int n) {
	__m256 h = _mm512_castps512_ps256(v);
	if (n & 8) {
		_mm256_storeu_ps(p, h);
		h = _mm256_castpd_ps(_mm512_extractf64x4_pd(_mm512_castps_pd(v), 1));
		p += 8;
	}
	__m128 q = _mm256_castps256_ps128(h);
	if (n & 4) {
		_mm_storeu_ps(p, q);
		q = _mm256_extractf128_ps(h, 1);
		p += 4;
	}
	if (n & 2) {
		_mm_storel_pi((__m64*)p, q);
		q = _mm_movehl_ps(q, q);
		p += 2;
	}
	if (n & 1) _mm_store_ss(p, q);
}

// The entries stay in e between the passes, for the same reason; hence the limit on n.
#define GZ_SOFT 256
GZ_TARGET static void gz_softmax(float* a, int n, float scale) {
	__m512 e[GZ_SOFT / 16];
	const int nv = n - n % 8;
	const __m512 vs = _mm512_set1_ps(scale), low = _mm512_set1_ps(-INFINITY);
	__m512 mx = low;
	for (int i = 0; i < n; i += 16) {
		__m512 v = _mm512_mul_ps(_mm512_mask_loadu_ps(low, gz_first(n - i), a + i), vs);
		e[i / 16] = v;
		mx = _mm512_max_ps(v, mx);
	}
	const __m512 vt = _mm512_set1_ps(_mm512_reduce_max_ps(mx));
	__m256 s = _mm256_setzero_ps();
	for (int i = 0; i < n; i += 16) {
		__m512 v = gz_exp(_mm512_sub_ps(e[i / 16], vt));
		e[i / 16] = v;
		if (i + 8 <= nv) s = _mm256_add_ps(s, _mm512_castps512_ps256(v));
		if (i + 16 <= nv) s = _mm256_add_ps(s, _mm256_castpd_ps(_mm512_extractf64x4_pd(_mm512_castps_pd(v), 1)));
	}
	float t[8], sum = 0;
	_mm256_storeu_ps(t, s);
	for (int i = 0; i < 8; i++) sum += t[i];
	for (int i = nv; i < n; i++) sum += ((const float*)e)[i];
	const __m512 vsum = _mm512_set1_ps(sum);
	for (int i = 0; i < n; i += 16) { // the padding's weight is left out of the division: 1.2e-38 / sum is a slow denormal
		__m512 v = _mm512_maskz_div_ps(gz_first(n - i), e[i / 16], vsum);
		if (n - i >= 16) _mm512_storeu_ps(a + i, v);
		else gz_tail(a + i, v, n - i);
	}
}

// One block of the product: R rows x V vectors of columns, the last vector's lanes picked by m.
GZ_INLINE void gz_block(const int R, const int V, float* out, size_t ldo, const float* A, size_t lda, int k, const float* W,
                        size_t ldw, __mmask16 m, int accum) {
	__m512 c[GZ_ROWS][2];
	const __mmask16 mk[2] = {V == 1 ? m : (__mmask16)0xFFFF, m};
#pragma GCC unroll 12
	for (int r = 0; r < R; r++)
#pragma GCC unroll 2
		for (int j = 0; j < V; j++) c[r][j] = accum ? _mm512_maskz_loadu_ps(mk[j], out + r * ldo + j * 16) : _mm512_setzero_ps();
	for (int t = 0; t < k; t++) {
		__m512 w[2];
#pragma GCC unroll 2
		for (int j = 0; j < V; j++) w[j] = _mm512_maskz_loadu_ps(mk[j], W + (size_t)t * ldw + j * 16);
#pragma GCC unroll 12
		for (int r = 0; r < R; r++) {
			__m512 x = _mm512_set1_ps(A[r * lda + t]);
#pragma GCC unroll 2
			for (int j = 0; j < V; j++) c[r][j] = _mm512_fmadd_ps(w[j], x, c[r][j]);
		}
	}
#pragma GCC unroll 12
	for (int r = 0; r < R; r++)
#pragma GCC unroll 2
		for (int j = 0; j < V; j++) _mm512_mask_storeu_ps(out + r * ldo + j * 16, mk[j], c[r][j]);
}

#define GZ_CASE(R) \
	case R: \
		if (V == 1) gz_block(R, 1, out, ldo, A, lda, k, W, ldw, m, accum); \
		else gz_block(R, 2, out, ldo, A, lda, k, W, ldw, m, accum); \
		break;
GZ_TARGET static void gz_blocks(int R, int V, float* out, size_t ldo, const float* A, size_t lda, int k, const float* W,
                                size_t ldw, __mmask16 m, int accum) {
	switch (R) { // constant row and vector counts per case, so each compiles to its own unrolled loop
		GZ_CASE(1) GZ_CASE(2) GZ_CASE(3) GZ_CASE(4) GZ_CASE(5) GZ_CASE(6)
		GZ_CASE(7) GZ_CASE(8) GZ_CASE(9) GZ_CASE(10) GZ_CASE(11) GZ_CASE(12)
	}
}

// gn_vmul: out[m x n] (+)= A[m x k] . W[k x n]. The last rows are split evenly, since a block of one or two rows
// leaves the multipliers waiting for each other.
static void gz_mul(float* out, size_t ldo, const float* A, size_t lda, int m, int k, const float* W, size_t ldw, int n, int accum) {
	for (int j = 0; j < n; j += 32) {
		int nj = n - j < 32 ? n - j : 32, V = nj > 16 ? 2 : 1;
		__mmask16 last = (__mmask16)(0xFFFFu >> (16 * V - nj));
		for (int r = 0, R; r < m; r += R) {
			int left = m - r;
			R = left <= GZ_ROWS ? left : left < 2 * GZ_ROWS ? (left + 1) / 2 : GZ_ROWS;
			gz_blocks(R, V, out + r * ldo + j, ldo, A + r * lda, lda, k, W + j, ldw, last, accum);
		}
	}
}
#endif // __x86_64__ && GONET_HAVE_VEC
