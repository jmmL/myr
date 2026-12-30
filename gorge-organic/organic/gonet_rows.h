// Experiment 252: gonet_c.h's forward for many positions in one C call (gonet_rows.go).
//
// A searched move's play-outs ask the network one position at a time; gonet_forward_rows runs a worker's waiting
// positions together: their tokens (then their trunk rows, then their options) are stacked without padding, so
// every per-row product is one matrix product over all of them (Accelerate's AMX/SME units on the Mac, the
// register-blocked loops elsewhere), and only attention stays per position. The positions are rows of the Env's
// Buffers (index list rows[], strides T tokens and O options), so no per-position pointer crosses from Go.
// Arithmetic per element is gonet_forward_body's: the outputs differ from one-at-a-time only where a bigger
// product sums in another order (Accelerate), or not at all (the loop path; TestGoNetRows).

typedef struct {
	int n, T, O, deckK;                   // positions; Buffers strides (tokens, options, own-deck entries)
	const int32_t *rows, *want;           // Buffers row of each position; heads wanted (1 logits, 2 value, 3 both)
	const float *tf, *gf, *of, *deckN;    // Buffers arrays (base pointers)
	const int32_t *ti, *gi, *oi, *ntok, *nopt, *deckI;
	float *logits, *value;                // outputs, by Buffers row (stride O; one per row), only the heads wanted
} gonet_rows_in;

// gonet_rows_floats: scratch floats for the batch (gonet_rows.go sizes its buffer): totals of tokens, trunk rows
// (tokens + 1 per position), options; the longest trunk segment; the position count.
static size_t gonet_rows_floats(const gonet_w* w, size_t Tt, size_t H1, size_t NO, size_t maxT1, size_t n) {
	size_t d = w->D, Tm = Tt ? Tt : 1, no = NO ? NO : 1;
	return Tt * w->tokNF + 4 * Tm * d + 3 * H1 * d + H1 * 3 * d + maxT1 * maxT1 + maxT1 * d + H1 * w->FF +
	       n * (w->gloNF + 3 * d + 3 * d) + no * (w->optNF + 5 * d) + 64;
}

static void gn_layer_rows(const gonet_w* w, int mode, const gonet_layer* L, float* h, float* y, float* qkv,
                          float* att, float* kt, float* tmp, float* f, int H1, const int32_t* seg, int nseg) {
	int d = w->D, H = w->H, dh = d / H, FF = w->FF;
	memcpy(y, h, sizeof(float) * (size_t)H1 * d);
	gn_layernorm(mode, y, H1, d, L->n1w, L->n1b);
	gn_lin(mode, qkv, y, H1, d, L->inT, 3 * d, L->inB, 0);
	float scale = (float)(1 / sqrt((double)dh));
	for (int s = 0; s < nseg; s++) {
		int o = seg[2 * s], T1 = seg[2 * s + 1];
		for (int hd = 0; hd < H; hd++) {
			const float* q = qkv + (size_t)o * 3 * d + hd * dh;
			const float* k = q + d;
			const float* v = q + 2 * d;
#ifdef GONET_HAVE_BLAS
			if (GN_ISBLAS(mode)) {
				cblas_sgemm(CblasRowMajor, CblasNoTrans, CblasTrans, T1, T1, dh, 1, q, 3 * d, k, 3 * d, 0, att, T1);
			} else
#endif
#ifdef GONET_HAVE_VEC
			if (mode == GONET_VEC) {
				gn_vscores(att, q, k, T1, dh, 3 * d, kt);
			} else
#endif
			{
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
			float* out = tmp + (size_t)o * d + hd * dh;
#ifdef GONET_HAVE_BLAS
			if (GN_ISBLAS(mode)) {
				cblas_sgemm(CblasRowMajor, CblasNoTrans, CblasNoTrans, T1, dh, T1, 1, att, T1, v, 3 * d, 0, out, d);
				continue;
			}
#endif
#ifdef GONET_HAVE_VEC
			if (mode == GONET_VEC) {
				gn_vmul(out, d, att, T1, T1, T1, v, 3 * d, dh, 0);
				continue;
			}
#endif
			for (int r = 0; r < T1; r++) {
				float* restrict orow = out + (size_t)r * d;
				memset(orow, 0, sizeof(float) * dh);
				const float* a = att + (size_t)r * T1;
				for (int c = 0; c < T1; c++) {
					float p = a[c];
					const float* restrict vr = v + (size_t)c * 3 * d;
					for (int t = 0; t < dh; t++) orow[t] += p * vr[t];
				}
			}
		}
	}
	gn_lin(mode, h, tmp, H1, d, L->outT, d, L->outB, 1);
	memcpy(y, h, sizeof(float) * (size_t)H1 * d);
	gn_layernorm(mode, y, H1, d, L->n2w, L->n2b);
	gn_lin(mode, f, y, H1, d, L->l1T, FF, L->l1B, 0);
	gn_gelu(mode, f, H1 * FF);
	gn_lin(mode, h, f, H1, FF, L->l2T, d, L->l2B, 1);
}

// ibuf: 5*n + Tt + 8 ints (offsets, segments, pointer rows).
GONET_HOT static void gonet_rows_body(const gonet_w* w, int mode, const gonet_rows_in* in, float* buf, int32_t* ibuf) {
	int d = w->D, A = w->A, nc = w->C, NI = w->tokNI, n = in->n;
	int32_t *tokOff = ibuf, *optOff = ibuf + n, *seg = ibuf + 2 * n, *prow = ibuf + 4 * n;
	size_t Tt = 0, H1 = 0, NO = 0;
	int maxT1 = 1;
	for (int b = 0; b < n; b++) {
		int r = in->rows[b], T = in->ntok[r], no = in->nopt[r] < in->O ? in->nopt[r] : in->O;
		tokOff[b] = (int32_t)Tt;
		optOff[b] = (int32_t)NO;
		seg[2 * b] = (int32_t)H1;
		seg[2 * b + 1] = T + 1;
		Tt += T;
		H1 += T + 1;
		if (T + 1 > maxT1) maxT1 = T + 1;
		if ((in->want[b] & 1) && no > 0) NO += no;
	}
	size_t Tm = Tt ? Tt : 1, no1 = NO ? NO : 1;
	float* p = buf;
	float *tfc = p; p += Tt * w->tokNF;
	float *x = p; p += Tm * d;
	float *x0 = p; p += Tm * d;
	float *pin = p; p += Tm * d;
	float *pout = p; p += Tm * d;
	float *h = p; p += H1 * d;
	float *y = p; p += H1 * d;
	float *tmp = p; p += H1 * d;
	float *qkv = p; p += H1 * 3 * d;
	float *att = p; p += (size_t)maxT1 * maxT1;
	float *kt = p; p += (size_t)maxT1 * d;
	float *f = p; p += H1 * w->FF;
	float *gfc = p; p += (size_t)n * w->gloNF;
	float *g = p; p += (size_t)n * d;
	float *dk = p; p += (size_t)n * d;
	float *dkh = p; p += (size_t)n * d;
	float *vin = p; p += (size_t)n * 2 * d;
	float *hgw = p; p += (size_t)n * d;
	float *ofc = p; p += no1 * w->optNF;
	float *o = p; p += no1 * d;
	float *osrc = p; p += no1 * d;
	float *otgt = p; p += no1 * d;
	float *oab = p; p += no1 * d;
	float *oout = p; p += no1 * d;
	// tokens
	for (int b = 0; b < n; b++) {
		int r = in->rows[b], T = in->ntok[r];
		const int32_t* ti = in->ti + (size_t)r * in->T * NI;
		memcpy(tfc + (size_t)tokOff[b] * w->tokNF, in->tf + (size_t)r * in->T * w->tokNF, sizeof(float) * T * w->tokNF);
		for (int k = 0; k < T; k++) {
			const int32_t* t = ti + (size_t)k * NI;
			float* xr = x + (size_t)(tokOff[b] + k) * d;
			int cid = t[0];
			memcpy(xr, gn_row(w->card, cid, d, nc), sizeof(float) * d);
			gn_add(xr, gn_row(w->zone, t[1], d, w->nzone), d);
			int c = t[2] > 1 ? 1 : t[2];
			gn_add(xr, gn_row(w->ctrl, c, d, 2), d);
			gn_add(xr, gn_row(w->stack, t[6], d, w->nstack), d);
			if (t[3] > 0) {
				int a = t[3] - 1;
				if (a > A - 1) a = A - 1;
				gn_add(xr, gn_row(w->ab, gn_clamp(cid, nc) * A + a, d, nc * A), d);
			}
		}
	}
	gn_lin(mode, x, tfc, (int)Tt, w->tokNF, w->tokLinT, d, w->tokLinB, 1);
	if (Tt) memcpy(x0, x, sizeof(float) * Tt * d);
	static const int cols[3] = {4, 5, 7};
	for (int pp = 0; pp < 4; pp++) {
		if (pp == 3 && !w->incT) break;
		int m = 0;
		for (int b = 0; b < n; b++) {
			int r = in->rows[b], T = in->ntok[r], o = tokOff[b];
			const int32_t* ti = in->ti + (size_t)r * in->T * NI;
			for (int k = 0; k < T; k++) {
				if (pp < 3) {
					int q = ti[(size_t)k * NI + cols[pp]];
					if (q <= 0) continue;
					if (q - 1 < T) memcpy(pin + (size_t)m * d, x0 + (size_t)(o + q - 1) * d, sizeof(float) * d);
					else memset(pin + (size_t)m * d, 0, sizeof(float) * d);
					prow[m++] = o + k;
				} else {
					int target = ti[(size_t)k * NI + 7] - 1;
					if (target >= 0 && target < T) {
						memcpy(pin + (size_t)m * d, x0 + (size_t)(o + k) * d, sizeof(float) * d);
						prow[m++] = o + target;
					}
				}
			}
		}
		if (!m) continue;
		gn_lin(mode, pout, pin, m, d, pp < 3 ? w->ptrT[pp] : w->incT, d, 0, 0);
		for (int j = 0; j < m; j++) gn_add(x + (size_t)prow[j] * d, pout + (size_t)j * d, d);
	}
	gn_layernorm(mode, x, (int)Tt, d, w->tokNormW, w->tokNormB);
	// summary tokens
	for (int b = 0; b < n; b++)
		memcpy(gfc + (size_t)b * w->gloNF, in->gf + (size_t)in->rows[b] * w->gloNF, sizeof(float) * w->gloNF);
	gn_lin(mode, g, gfc, n, w->gloNF, w->gloLinT, d, w->gloLinB, 0);
	int ndk = 0;
	for (int b = 0; b < n; b++) {
		int r = in->rows[b];
		const int32_t* gi = in->gi + (size_t)r * w->gloNI;
		float* gb = g + (size_t)b * d;
		gn_add(gb, gn_row(w->decision, gi[0], d, w->ndec), d);
		gn_add(gb, gn_row(w->choice, gi[1], d, w->nchoice), d);
		gn_add(gb, gn_row(w->step, gi[2], d, w->nstep), d);
		gn_add(gb, gn_row(w->card, gi[3], d, nc), d);
		if (gi[4] > 0) {
			int a = gi[4] - 1;
			if (a > A - 1) a = A - 1;
			gn_add(gb, gn_row(w->ab, gn_clamp(gi[3], nc) * A + a, d, nc * A), d);
		}
		gn_add(gb, gn_row(w->tgtSlot, gi[5] > 15 ? 15 : gi[5], d, 16), d);
		if (w->deck0T && in->deckK > 0) {
			float* dkb = dk + (size_t)ndk * d;
			memset(dkb, 0, sizeof(float) * d);
			const int32_t* di = in->deckI + (size_t)r * in->deckK;
			const float* dn = in->deckN + (size_t)r * in->deckK;
			float tot = 0;
			for (int k = 0; k < in->deckK && di[k] != 0; k++) {
				const float* c = gn_row(w->card, di[k], d, nc);
				float wk = dn[k];
				for (int j = 0; j < d; j++) dkb[j] += wk * c[j];
				tot += wk;
			}
			if (tot > 0) {
				for (int j = 0; j < d; j++) dkb[j] /= tot;
				prow[ndk++] = b;
			}
		}
	}
	if (ndk) {
		gn_lin(mode, dkh, dk, ndk, d, w->deck0T, d, w->deck0B, 0);
		gn_gelu(mode, dkh, ndk * d);
		float* dko = dk; // dk is read; reuse as output after the first product
		gn_lin(mode, dko, dkh, ndk, d, w->deck2T, d, 0, 0);
		for (int j = 0; j < ndk; j++) { // as gn_lin(g, dkh, accum, bias): (g + W·h) + bias
			float* gb = g + (size_t)prow[j] * d;
			gn_add(gb, dko + (size_t)j * d, d);
			gn_add(gb, w->deck2B, d);
		}
	}
	// trunk
	for (int b = 0; b < n; b++) {
		int T = seg[2 * b + 1] - 1;
		memcpy(h + (size_t)seg[2 * b] * d, g + (size_t)b * d, sizeof(float) * d);
		if (T > 0) memcpy(h + (size_t)(seg[2 * b] + 1) * d, x + (size_t)tokOff[b] * d, sizeof(float) * T * d);
	}
	for (int li = 0; li < w->L; li++) gn_layer_rows(w, mode, &w->lay[li], h, y, qkv, att, kt, tmp, f, (int)H1, seg, n);
	gn_layernorm(mode, h, (int)H1, d, w->outNormW, w->outNormB);
	// value head
	int nv = 0;
	for (int b = 0; b < n; b++) {
		if (!(in->want[b] & 2)) continue;
		int T = seg[2 * b + 1] - 1;
		const float* hb = h + (size_t)seg[2 * b] * d;
		float* vi = vin + (size_t)nv * 2 * d;
		memcpy(vi, hb, sizeof(float) * d);
		memset(vi + d, 0, sizeof(float) * d);
		if (T > 0) {
			for (int k = 1; k <= T; k++) gn_add(vi + d, hb + (size_t)k * d, d);
			for (int i = d; i < 2 * d; i++) vi[i] /= (float)T;
		}
		prow[nv++] = b;
	}
	if (nv) {
		float* vh = dkh; // n x d, free now
		gn_lin(mode, vh, vin, nv, 2 * d, w->v0T, d, w->v0B, 0);
		gn_gelu(mode, vh, nv * d);
		for (int j = 0; j < nv; j++) {
			const float* hr = vh + (size_t)j * d;
			float v = gn_dotb(mode, w->v2W, hr, d, w->v2B[0]);
			in->value[in->rows[prow[j]]] = (float)tanh((double)v);
		}
	}
	if (!NO) return;
	// option heads, stacked
	int nl = 0;
	for (int b = 0; b < n; b++) {
		int r = in->rows[b], no = in->nopt[r] < in->O ? in->nopt[r] : in->O;
		if (!(in->want[b] & 1) || no <= 0) continue;
		int T = seg[2 * b + 1] - 1;
		const float* hb = h + (size_t)seg[2 * b] * d;
		const int32_t* ti = in->ti + (size_t)r * in->T * NI;
		const int32_t* oi = in->oi + (size_t)r * in->O * w->optNI;
		memcpy(ofc + (size_t)optOff[b] * w->optNF, in->of + (size_t)r * in->O * w->optNF, sizeof(float) * no * w->optNF);
		for (int j = 0; j < no; j++) {
			size_t q = (size_t)optOff[b] + j;
			const int32_t* rr = oi + (size_t)j * w->optNI;
			const float* src = (rr[1] <= 0 || rr[1] > T) ? w->none : hb + (size_t)rr[1] * d;
			const float* tgt = (rr[2] <= 0 || rr[2] > T) ? w->none : hb + (size_t)rr[2] * d;
			memcpy(osrc + q * d, src, sizeof(float) * d);
			memcpy(otgt + q * d, tgt, sizeof(float) * d);
			if (rr[3] > 0) {
				int sc = 0;
				if (rr[1] > 0 && rr[1] - 1 < T) sc = ti[(size_t)(rr[1] - 1) * NI];
				int a = rr[3] - 1;
				if (a > A - 1) a = A - 1;
				memcpy(oab + q * d, gn_row(w->ab, gn_clamp(sc, nc) * A + a, d, nc * A), sizeof(float) * d);
			} else {
				memset(oab + q * d, 0, sizeof(float) * d);
			}
			float* oq = o + q * d;
			memcpy(oq, gn_row(w->act, rr[0], d, w->nact), sizeof(float) * d);
			gn_add(oq, gn_row(w->mode, rr[4], d, w->nmode), d);
		}
		memcpy(vin + (size_t)nl * d, hb, sizeof(float) * d); // hg rows of the positions with options
		prow[nl++] = b;
	}
	gn_lin(mode, o, ofc, (int)NO, w->optNF, w->optLinT, d, w->optLinB, 1);
	gn_lin(mode, o, osrc, (int)NO, d, w->optSrcT, d, 0, 1);
	gn_lin(mode, o, otgt, (int)NO, d, w->optTgtT, d, 0, 1);
	gn_lin(mode, o, oab, (int)NO, d, w->optAbT, d, 0, 1);
	gn_lin(mode, hgw, vin, nl, d, w->sc0hT, d, w->sc0B, 0);
	gn_lin(mode, oout, o, (int)NO, d, w->sc0aT, d, 0, 0);
	for (int j = 0; j < nl; j++) {
		int b = prow[j], r = in->rows[b], no = in->nopt[r] < in->O ? in->nopt[r] : in->O;
		float* lg = in->logits + (size_t)r * in->O;
		for (int k = 0; k < no; k++) {
			float* hj = oout + (size_t)(optOff[b] + k) * d;
			gn_add(hj, hgw + (size_t)j * d, d);
			gn_gelu(mode, hj, d);
			float l = gn_dotb(mode, w->sc2W, hj, d, w->sc2B[0]);
			if (l < -30 || l != l) l = -30;
			lg[k] = l;
		}
	}
}

static void gonet_forward_rows(const gonet_w* w, int mode, const gonet_rows_in* in, float* buf, int32_t* ibuf) {
	mode = gonet_mode(mode);
#ifdef GONET_HAVE_BLAS
	if (GN_ISBLAS(mode)) { // exp 090: no signal may reach a thread inside Accelerate; block once per batch
		sigset_t all, old;
		sigfillset(&all);
		sigdelset(&all, SIGSEGV); sigdelset(&all, SIGBUS); sigdelset(&all, SIGFPE);
		sigdelset(&all, SIGILL); sigdelset(&all, SIGTRAP);
		pthread_sigmask(SIG_BLOCK, &all, &old);
		gonet_rows_body(w, mode, in, buf, ibuf);
		pthread_sigmask(SIG_SETMASK, &old, 0);
		return;
	}
#endif
	gonet_rows_body(w, mode, in, buf, ibuf);
}
