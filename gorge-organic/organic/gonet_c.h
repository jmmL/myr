// Experiment 154: the organic model's forward pass (gonet.go's ForwardDeck) as one C call, for gonet_c.go.
//
// Why: the Go forward makes 30-odd calls into Accelerate per position (each a cgo crossing plus two
// pthread_sigmask system calls, see gonet_gemm_darwin.go) on matrices of a few dozen rows; here the whole position
// is one crossing, with signals blocked once around it when Accelerate is used.
// Two matrix paths, chosen per call:
//   GONET_BLAS  cblas_sgemm (Accelerate on darwin), signals blocked for the whole forward (exp 090 corruption);
//   GONET_LOOP  plain C loops over weights stored transposed (k x n), so the inner loop is a contiguous axpy the
//               compiler vectorises without reassociating sums; no Accelerate, so nothing to mask.
// Exp 295 adds two more, with the softmax, GELU and layer norm in explicit vectors (gonet_vec.h):
//   GONET_VEC   gonet_vec.h's own products (x86-64-v3 and arm64); no Accelerate, so nothing to mask;
//   GONET_VBLAS Accelerate's products (darwin only).
// Arithmetic mirrors gonet.go: layer norm in double, exact GELU via erf32, softmax with double exp, value tanh in
// double (softmax exp in float). Results differ from the Go path only by float summation order (TestGoNetC: logits/value within 1e-4).
#include <math.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#if defined(GONET_ACCEL)
#include <Accelerate/Accelerate.h>
#include <pthread.h>
#include <signal.h>
#define GONET_HAVE_BLAS 1
#endif
#include "gonet_vec.h"

#if defined(__x86_64__) && defined(__GNUC__) && !defined(__clang__)
// Linux boxes (Kaggle): an AVX2+FMA copy of the hot loops, picked at load time; SSE2 elsewhere
#define GONET_HOT __attribute__((target_clones("arch=x86-64-v3", "default"), flatten))
#else
#define GONET_HOT
#endif

#define GONET_MAXL 8
enum { GONET_GO = 0, GONET_BLAS = 1, GONET_LOOP = 2, GONET_VEC = 3, GONET_VBLAS = 4 };
#define GN_ISBLAS(mode) ((mode) == GONET_BLAS || (mode) == GONET_VBLAS)
#define GN_ISVEC(mode) ((mode) == GONET_VEC || (mode) == GONET_VBLAS)

// gonet_mode: the mode this build runs when asked for one (an unavailable one falls back to the nearest it has).
static int gonet_mode(int mode) {
#ifndef GONET_HAVE_VEC
	if (GN_ISVEC(mode)) mode = GONET_BLAS;
#endif
#ifndef GONET_HAVE_BLAS
	if (mode == GONET_VBLAS) mode = GONET_VEC;
	if (mode == GONET_BLAS) mode = GONET_LOOP;
#endif
	return mode;
}

typedef struct {
	const float *n1w, *n1b, *inT, *inB, *outT, *outB, *n2w, *n2b, *l1T, *l1B, *l2T, *l2B;
} gonet_layer;

typedef struct {
	int D, H, FF, A, C, L;
	int tokNF, tokNI, gloNF, gloNI, optNF, optNI;
	int nzone, nstack, ndec, nchoice, nstep, nact, nmode;
	const float *card, *ab, *none, *zone, *ctrl, *stack;
	const float *tokLinT, *tokLinB, *ptrT[3], *incT, *tokNormW, *tokNormB;
	const float *gloLinT, *gloLinB, *decision, *choice, *step, *tgtSlot, *outNormW, *outNormB;
	const float *act, *mode, *optLinT, *optLinB, *optSrcT, *optTgtT, *optAbT;
	const float *sc0aT, *sc0hT, *sc0B, *sc2W, *sc2B, *v0T, *v0B, *v2W, *v2B;
	const float *deck0T, *deck0B, *deck2T, *deck2B;
	gonet_layer lay[GONET_MAXL];
} gonet_w;

static inline const float* gn_row(const float* tbl, int i, int d, int rows) {
	if (i < 0) i = 0;
	if (i >= rows) i = rows - 1;
	return tbl + (size_t)i * d;
}
static inline int gn_clamp(int i, int n) { return i < 0 ? 0 : (i >= n ? n - 1 : i); }
static inline void gn_add(float* restrict dst, const float* restrict src, int n) {
	for (int i = 0; i < n; i++) dst[i] += src[i];
}

static void gn_layernorm(int mode, float* x, int m, int d, const float* w, const float* b) {
#ifdef GONET_HAVE_VEC
	if (GN_ISVEC(mode)) {
		gn_vlayernorm(x, m, d, w, b);
		return;
	}
#endif
	for (int r = 0; r < m; r++) {
		float* v = x + (size_t)r * d;
		double mu = 0;
		for (int i = 0; i < d; i++) mu += (double)v[i];
		mu /= d;
		double vr = 0;
		for (int i = 0; i < d; i++) { double e = (double)v[i] - mu; vr += e * e; }
		double inv = 1 / sqrt(vr / d + 1e-5);
		for (int i = 0; i < d; i++) v[i] = (float)(((double)v[i] - mu) * inv) * w[i] + b[i];
	}
}

static inline float gn_erf32(float x) {
	if (x > 4) x = 4; else if (x < -4) x = -4;
	float x2 = x * x;
	float p = x2 * -2.72614225801306e-10f + 2.77068142495902e-08f;
	p = x2 * p + -2.10102402082508e-06f;
	p = x2 * p + -5.69250639462346e-05f;
	p = x2 * p + -7.34990630326855e-04f;
	p = x2 * p + -2.95459980854025e-03f;
	p = x2 * p + -1.60960333262415e-02f;
	p = x * p;
	float q = x2 * -1.45660718464996e-05f + -2.13374055278905e-04f;
	q = x2 * q + -1.68282697438203e-03f;
	q = x2 * q + -7.37332916720468e-03f;
	q = x2 * q + -1.42647390514189e-02f;
	return p / q;
}
static void gn_gelu(int mode, float* x, int n) {
#ifdef GONET_HAVE_VEC
	if (GN_ISVEC(mode)) {
		gn_vgelu(x, n);
		return;
	}
#endif
	for (int i = 0; i < n; i++) x[i] = 0.5f * x[i] * (1 + gn_erf32(x[i] * 0.70710678118654752f));
}

// b + sum(w * x)
static inline float gn_dotb(int mode, const float* w, const float* x, int n, float b) {
#ifdef GONET_HAVE_VEC
	if (GN_ISVEC(mode)) return b + gn_vdot(w, x, n);
#endif
	for (int i = 0; i < n; i++) b += w[i] * x[i];
	return b;
}
// softmax(a * scale) of each row of a[T x T]
static inline void gn_softmax(int mode, float* att, int T, float scale) {
	for (int r = 0; r < T; r++) {
		float* a = att + (size_t)r * T;
#ifdef GONET_HAVE_VEC
		if (GN_ISVEC(mode)) {
			gn_vsoftmax(a, T, scale);
			continue;
		}
#endif
		float mx = -INFINITY;
		for (int i = 0; i < T; i++) { a[i] *= scale; if (a[i] > mx) mx = a[i]; }
		float sum = 0;
		for (int i = 0; i < T; i++) { a[i] = expf(a[i] - mx); sum += a[i]; }
		for (int i = 0; i < T; i++) a[i] /= sum;
	}
}

// out[m x n] (+)= x[m x k] . Wt[k x n] (+ b), Wt being PyTorch's W[n x k] transposed. acc keeps out.
static void gn_lin(int mode, float* restrict out, const float* restrict x, int m, int k, const float* restrict Wt, int n,
                   const float* b, int accum) {
	if (m <= 0) return;
#ifdef GONET_HAVE_BLAS
	if (GN_ISBLAS(mode)) {
		cblas_sgemm(CblasRowMajor, CblasNoTrans, CblasNoTrans, m, n, k, 1, x, k, Wt, n, accum ? 1 : 0, out, n);
		if (b) for (int r = 0; r < m; r++) gn_add(out + (size_t)r * n, b, n);
		return;
	}
#endif
#ifdef GONET_HAVE_VEC
	if (mode == GONET_VEC) {
		gn_vmul(out, n, x, k, m, k, Wt, n, n, accum);
		if (b) for (int r = 0; r < m; r++) gn_add(out + (size_t)r * n, b, n);
		return;
	}
#endif
	// register-blocked: 4 rows x 16 columns of out in accumulators, one pass over k per block
	int r = 0;
	for (; r + 4 <= m; r += 4) {
		const float* x0 = x + (size_t)r * k;
		for (int j0 = 0; j0 < n; j0 += 16) {
			int nj = n - j0 < 16 ? n - j0 : 16;
			float acc[4][16];
			for (int i = 0; i < 4; i++)
				for (int j = 0; j < 16; j++) acc[i][j] = (j < nj && accum) ? out[(size_t)(r + i) * n + j0 + j] : 0;
			if (nj == 16) {
				for (int t = 0; t < k; t++) {
					const float* restrict w = Wt + (size_t)t * n + j0;
					float a0 = x0[t], a1 = x0[k + t], a2 = x0[2 * k + t], a3 = x0[3 * k + t];
					for (int j = 0; j < 16; j++) {
						acc[0][j] += a0 * w[j];
						acc[1][j] += a1 * w[j];
						acc[2][j] += a2 * w[j];
						acc[3][j] += a3 * w[j];
					}
				}
			} else {
				for (int t = 0; t < k; t++) {
					const float* w = Wt + (size_t)t * n + j0;
					for (int i = 0; i < 4; i++) {
						float a = x0[(size_t)i * k + t];
						for (int j = 0; j < nj; j++) acc[i][j] += a * w[j];
					}
				}
			}
			for (int i = 0; i < 4; i++) {
				float* o = out + (size_t)(r + i) * n + j0;
				for (int j = 0; j < nj; j++) o[j] = acc[i][j] + (b ? b[j0 + j] : 0);
			}
		}
	}
	for (; r < m; r++) {
		float* restrict o = out + (size_t)r * n;
		const float* xr = x + (size_t)r * k;
		if (!accum) memset(o, 0, sizeof(float) * n);
		for (int t = 0; t < k; t++) {
			float a = xr[t];
			if (a == 0) continue; // exact: adding 0·w changes nothing (weights are finite)
			const float* restrict w = Wt + (size_t)t * n;
			for (int j = 0; j < n; j++) o[j] += a * w[j];
		}
		if (b) gn_add(o, b, n);
	}
}

typedef struct { float *x, *x0, *pin, *pout, *h, *y, *qkv, *att, *kt, *tmp, *f, *oin, *hid, *dk, *dkh, *o, *osrc, *otgt, *oab, *hgw, *oout; } gn_buf;

// gonet_buf_floats: scratch floats the forward needs for T tokens and nopt options (gonet_c.go sizes its buffer).
static size_t gonet_buf_floats(const gonet_w* w, int T, int nopt) {
	size_t d = w->D, T1 = T + 1, no = nopt > 0 ? nopt : 1, Tm = T > 0 ? T : 1;
	return 4 * Tm * d + 3 * T1 * d + T1 * 3 * d + T1 * T1 + T1 * d + T1 * w->FF + 2 * d + 4 * d + 5 * no * d + 16;
}

static void gn_split(const gonet_w* w, float* p, int T, int nopt, gn_buf* B) {
	size_t d = w->D, T1 = T + 1, no = nopt > 0 ? nopt : 1, Tm = T > 0 ? T : 1;
	B->x = p; p += Tm * d; B->x0 = p; p += Tm * d; B->pin = p; p += Tm * d; B->pout = p; p += Tm * d;
	B->h = p; p += T1 * d; B->y = p; p += T1 * d; B->tmp = p; p += T1 * d;
	B->qkv = p; p += T1 * 3 * d; B->att = p; p += T1 * T1; B->kt = p; p += T1 * d; B->f = p; p += T1 * w->FF;
	B->oin = p; p += 2 * d; B->hid = p; p += d; B->dk = p; p += d; B->dkh = p; p += d; B->hgw = p; p += d;
	B->o = p; p += no * d; B->osrc = p; p += no * d; B->otgt = p; p += no * d; B->oab = p; p += no * d;
	B->oout = p; p += no * d;
}

static void gn_layer(const gonet_w* w, int mode, const gonet_layer* L, gn_buf* B, int T1) {
	int d = w->D, H = w->H, dh = d / H, FF = w->FF;
	memcpy(B->y, B->h, sizeof(float) * T1 * d);
	gn_layernorm(mode, B->y, T1, d, L->n1w, L->n1b);
	gn_lin(mode, B->qkv, B->y, T1, d, L->inT, 3 * d, L->inB, 0);
	float scale = (float)(1 / sqrt((double)dh));
	for (int hd = 0; hd < H; hd++) {
		const float* q = B->qkv + hd * dh;
		const float* k = B->qkv + d + hd * dh;
		const float* v = B->qkv + 2 * d + hd * dh;
		float* att = B->att;
#ifdef GONET_HAVE_BLAS
		if (GN_ISBLAS(mode)) {
			cblas_sgemm(CblasRowMajor, CblasNoTrans, CblasTrans, T1, T1, dh, 1, q, 3 * d, k, 3 * d, 0, att, T1);
		} else
#endif
#ifdef GONET_HAVE_VEC
		if (mode == GONET_VEC) {
			gn_vscores(att, q, k, T1, dh, 3 * d, B->kt);
		} else
#endif
		{
			float* kt = B->kt; // this head's keys transposed: kt[t][c] = K[c][t]
			for (int c = 0; c < T1; c++)
				for (int t = 0; t < dh; t++) kt[t * T1 + c] = k[(size_t)c * 3 * d + t];
			for (int r = 0; r < T1; r++) {
				float* restrict a = att + (size_t)r * T1;
				memset(a, 0, sizeof(float) * T1);
				const float* qr = q + (size_t)r * 3 * d;
				for (int t = 0; t < dh; t++) {
					float qv = qr[t];
					const float* restrict kr = kt + t * T1;
					for (int c = 0; c < T1; c++) a[c] += qv * kr[c];
				}
			}
		}
		gn_softmax(mode, att, T1, scale);
#ifdef GONET_HAVE_BLAS
		if (GN_ISBLAS(mode)) {
			cblas_sgemm(CblasRowMajor, CblasNoTrans, CblasNoTrans, T1, dh, T1, 1, att, T1, v, 3 * d, 0, B->tmp + hd * dh, d);
			continue;
		}
#endif
#ifdef GONET_HAVE_VEC
		if (mode == GONET_VEC) {
			gn_vmul(B->tmp + hd * dh, d, att, T1, T1, T1, v, 3 * d, dh, 0);
			continue;
		}
#endif
		for (int r = 0; r < T1; r++) {
			float* restrict o = B->tmp + (size_t)r * d + hd * dh;
			memset(o, 0, sizeof(float) * dh);
			const float* a = att + (size_t)r * T1;
			for (int c = 0; c < T1; c++) {
				float p = a[c];
				const float* restrict vr = v + (size_t)c * 3 * d;
				for (int t = 0; t < dh; t++) o[t] += p * vr[t];
			}
		}
	}
	gn_lin(mode, B->h, B->tmp, T1, d, L->outT, d, L->outB, 1);
	memcpy(B->y, B->h, sizeof(float) * T1 * d);
	gn_layernorm(mode, B->y, T1, d, L->n2w, L->n2b);
	gn_lin(mode, B->f, B->y, T1, d, L->l1T, FF, L->l1B, 0);
	gn_gelu(mode, B->f, T1 * FF);
	gn_lin(mode, B->h, B->f, T1, FF, L->l2T, d, L->l2B, 1);
}

// gonet_forward: one position, as GoNet.ForwardDeck. want: 1 logits, 2 value, 3 both (exp 153: skip the head the
// caller does not read). Returns the value (0 when not wanted); logits[:nopt] when wanted.
GONET_HOT static float gonet_forward_body(const gonet_w* w, int mode, int want, const float* tf, const int32_t* ti, int T,
                                const float* gf, const int32_t* gi, const int32_t* oi, const float* of, int nopt,
                                const int32_t* deckI, const float* deckN, int deckK, float* logits, float* buf,
                                int32_t* rows) {
	int d = w->D, A = w->A, nc = w->C, NI = w->tokNI;
	gn_buf B;
	gn_split(w, buf, T, nopt, &B);
	// tokens
	for (int k = 0; k < T; k++) {
		const int32_t* t = ti + (size_t)k * NI;
		float* x = B.x + (size_t)k * d;
		int cid = t[0];
		memcpy(x, gn_row(w->card, cid, d, nc), sizeof(float) * d);
		gn_add(x, gn_row(w->zone, t[1], d, w->nzone), d);
		int c = t[2] > 1 ? 1 : t[2];
		gn_add(x, gn_row(w->ctrl, c, d, 2), d);
		gn_add(x, gn_row(w->stack, t[6], d, w->nstack), d);
		if (t[3] > 0) {
			int a = t[3] - 1;
			if (a > A - 1) a = A - 1;
			gn_add(x, gn_row(w->ab, gn_clamp(cid, nc) * A + a, d, nc * A), d);
		}
	}
	gn_lin(mode, B.x, tf, T, w->tokNF, w->tokLinT, d, w->tokLinB, 1);
	if (T > 0) memcpy(B.x0, B.x, sizeof(float) * T * d);
	static const int cols[3] = {4, 5, 7};
	for (int pp = 0; pp < 3; pp++) {
		int m = 0;
		for (int k = 0; k < T; k++) {
			int p = ti[(size_t)k * NI + cols[pp]];
			if (p <= 0) continue;
			if (p - 1 < T) memcpy(B.pin + (size_t)m * d, B.x0 + (size_t)(p - 1) * d, sizeof(float) * d);
			else memset(B.pin + (size_t)m * d, 0, sizeof(float) * d);
			rows[m++] = k;
		}
		if (!m) continue;
		gn_lin(mode, B.pout, B.pin, m, d, w->ptrT[pp], d, 0, 0);
		for (int j = 0; j < m; j++) gn_add(B.x + (size_t)rows[j] * d, B.pout + (size_t)j * d, d);
	}
	if (w->incT) {
		int m = 0;
		for (int k = 0; k < T; k++) {
			int target = ti[(size_t)k * NI + 7] - 1;
			if (target >= 0 && target < T) {
				memcpy(B.pin + (size_t)m * d, B.x0 + (size_t)k * d, sizeof(float) * d);
				rows[m++] = target;
			}
		}
		if (m) {
			gn_lin(mode, B.pout, B.pin, m, d, w->incT, d, 0, 0);
			for (int j = 0; j < m; j++) gn_add(B.x + (size_t)rows[j] * d, B.pout + (size_t)j * d, d);
		}
	}
	gn_layernorm(mode, B.x, T, d, w->tokNormW, w->tokNormB);
	// summary token, then the trunk over [summary; tokens]
	int T1 = T + 1;
	float* g = B.h;
	gn_lin(mode, g, gf, 1, w->gloNF, w->gloLinT, d, w->gloLinB, 0);
	gn_add(g, gn_row(w->decision, gi[0], d, w->ndec), d);
	gn_add(g, gn_row(w->choice, gi[1], d, w->nchoice), d);
	gn_add(g, gn_row(w->step, gi[2], d, w->nstep), d);
	gn_add(g, gn_row(w->card, gi[3], d, nc), d);
	if (gi[4] > 0) {
		int a = gi[4] - 1;
		if (a > A - 1) a = A - 1;
		gn_add(g, gn_row(w->ab, gn_clamp(gi[3], nc) * A + a, d, nc * A), d);
	}
	gn_add(g, gn_row(w->tgtSlot, gi[5] > 15 ? 15 : gi[5], d, 16), d);
	if (w->deck0T) {
		memset(B.dk, 0, sizeof(float) * d);
		float tot = 0;
		for (int k = 0; k < deckK && deckI[k] != 0; k++) {
			const float* c = gn_row(w->card, deckI[k], d, nc);
			float wk = deckN[k];
			for (int j = 0; j < d; j++) B.dk[j] += wk * c[j];
			tot += wk;
		}
		if (tot > 0) {
			for (int j = 0; j < d; j++) B.dk[j] /= tot;
			gn_lin(mode, B.dkh, B.dk, 1, d, w->deck0T, d, w->deck0B, 0);
			gn_gelu(mode, B.dkh, d);
			gn_lin(mode, g, B.dkh, 1, d, w->deck2T, d, w->deck2B, 1);
		}
	}
	if (T > 0) memcpy(B.h + d, B.x, sizeof(float) * T * d);
	for (int li = 0; li < w->L; li++) gn_layer(w, mode, &w->lay[li], &B, T1);
	gn_layernorm(mode, B.h, T1, d, w->outNormW, w->outNormB);
	const float* hg = B.h;
	float value = 0;
	if (want & 2) { // value: tanh(mlp([hg, mean of token rows]))
		memcpy(B.oin, hg, sizeof(float) * d);
		memset(B.oin + d, 0, sizeof(float) * d);
		if (T > 0) {
			for (int k = 1; k < T1; k++) gn_add(B.oin + d, B.h + (size_t)k * d, d);
			for (int i = d; i < 2 * d; i++) B.oin[i] /= (float)T;
		}
		gn_lin(mode, B.hid, B.oin, 1, 2 * d, w->v0T, d, w->v0B, 0);
		gn_gelu(mode, B.hid, d);
		float v = gn_dotb(mode, w->v2W, B.hid, d, w->v2B[0]);
		value = (float)tanh((double)v);
	}
	if (!(want & 1) || nopt <= 0) return value;
	for (int j = 0; j < nopt; j++) {
		const int32_t* r = oi + (size_t)j * w->optNI;
		const float* src = (r[1] <= 0 || r[1] > T) ? w->none : B.h + (size_t)r[1] * d;
		const float* tgt = (r[2] <= 0 || r[2] > T) ? w->none : B.h + (size_t)r[2] * d;
		memcpy(B.osrc + (size_t)j * d, src, sizeof(float) * d);
		memcpy(B.otgt + (size_t)j * d, tgt, sizeof(float) * d);
		if (r[3] > 0) {
			int sc = 0;
			if (r[1] > 0 && r[1] - 1 < T) sc = ti[(size_t)(r[1] - 1) * NI];
			int a = r[3] - 1;
			if (a > A - 1) a = A - 1;
			memcpy(B.oab + (size_t)j * d, gn_row(w->ab, gn_clamp(sc, nc) * A + a, d, nc * A), sizeof(float) * d);
		} else {
			memset(B.oab + (size_t)j * d, 0, sizeof(float) * d);
		}
		float* o = B.o + (size_t)j * d;
		memcpy(o, gn_row(w->act, r[0], d, w->nact), sizeof(float) * d);
		gn_add(o, gn_row(w->mode, r[4], d, w->nmode), d);
	}
	gn_lin(mode, B.o, of, nopt, w->optNF, w->optLinT, d, w->optLinB, 1);
	gn_lin(mode, B.o, B.osrc, nopt, d, w->optSrcT, d, 0, 1);
	gn_lin(mode, B.o, B.otgt, nopt, d, w->optTgtT, d, 0, 1);
	gn_lin(mode, B.o, B.oab, nopt, d, w->optAbT, d, 0, 1);
	// score.0 on [o, hg]: the hg half is shared by every option
	gn_lin(mode, B.hgw, hg, 1, d, w->sc0hT, d, w->sc0B, 0);
	gn_lin(mode, B.oout, B.o, nopt, d, w->sc0aT, d, 0, 0); // first d columns of each score.0 row
	for (int j = 0; j < nopt; j++) {
		float* hj = B.oout + (size_t)j * d;
		gn_add(hj, B.hgw, d);
		gn_gelu(mode, hj, d);
		float l = gn_dotb(mode, w->sc2W, hj, d, w->sc2B[0]);
		if (l < -30 || l != l) l = -30;
		logits[j] = l;
	}
	return value;
}

static float gonet_forward(const gonet_w* w, int mode, int want, const float* tf, const int32_t* ti, int T,
                           const float* gf, const int32_t* gi, const int32_t* oi, const float* of, int nopt,
                           const int32_t* deckI, const float* deckN, int deckK, float* logits, float* buf, int32_t* rows) {
	mode = gonet_mode(mode);
#ifdef GONET_HAVE_BLAS
	if (GN_ISBLAS(mode)) { // exp 090: no signal may reach a thread inside Accelerate; block once per forward
		sigset_t all, old;
		sigfillset(&all);
		sigdelset(&all, SIGSEGV); sigdelset(&all, SIGBUS); sigdelset(&all, SIGFPE);
		sigdelset(&all, SIGILL); sigdelset(&all, SIGTRAP);
		pthread_sigmask(SIG_BLOCK, &all, &old);
		float v = gonet_forward_body(w, mode, want, tf, ti, T, gf, gi, oi, of, nopt, deckI, deckN, deckK, logits, buf, rows);
		pthread_sigmask(SIG_SETMASK, &old, 0);
		return v;
	}
#endif
	return gonet_forward_body(w, mode, want, tf, ti, T, gf, gi, oi, of, nopt, deckI, deckN, deckK, logits, buf, rows);
}
