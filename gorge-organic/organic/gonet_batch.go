package organic

// Experiment 252: GoNet's forward for many positions in one call. The play-outs of a searched move ask the network
// one position at a time (one call of ~38 tiny matrix products each, batch 1); ForwardBatch runs a worker's waiting
// positions together, so every per-token product (token, pointer, attention projections, feed-forward, option
// heads) is one gemm over all the positions' rows, and only attention itself stays per position. Positions keep
// their real token counts (no padding): they are stacked, not padded.
//
// Same arithmetic as ForwardWant's Go path element by element (with the plain-Go gemm the outputs are bit-identical;
// test TestGoNetBatch); with Accelerate or OpenBLAS a bigger product may sum in another order (last-bit changes).

import "math"

// GoBatchRow is one position for ForwardBatch: its Buffers row slices (as ForwardWant takes them), the heads wanted,
// and where the logits go. Value is written by ForwardBatch (0 without WantValue).
type GoBatchRow struct {
	TF                   []float32
	TI                   []int32
	NTok                 int
	GF                   []float32
	GI                   []int32
	OI                   []int32
	OF                   []float32
	NOpt                 int
	DeckI                []int32
	DeckN                []float32
	Want                 int
	Logits               []float32 // [:NOpt] written when Want has WantLogits
	Value                float32
	tokOff, hOff, optOff int
}

// GoBatchScratch is ForwardBatch's working memory (one per goroutine).
type GoBatchScratch struct {
	x, x0, tfc, h, y, qkv, att, tmp, f  []float32
	ptrIn, ptrOut, g, gfc, dk, dkH, dkO []float32
	vIn, vHid, o, oSrc, oTgt, oAb, ofc  []float32
	oOut, hgW                           []float32
	rows                                []GoBatchRow
	ptrDst, dkRow, vRow, oRow, segs     []int32
	cbuf                                []float32 // the C batch's working memory (gonet_c.go)
	cint                                []int32
}

// rowsSrc: positions laid out as Env Buffers rows (strides T tokens, O options, deckK own-deck entries) and where
// their answers go (logits stride O, one value per row). Passing pinned Go memory with Go pointers inside to C is
// forbidden, so ForwardRows takes the arrays and row indices, never per-position slices.
type rowsSrc struct {
	T, O, deckK                   int
	tf, gf, of, deckN             []float32
	ti, gi, oi, ntok, nopt, deckI []int32
	logits, value                 []float32
}

// Set by gonet_c.go (cgo builds): the C batch forward.
var gonetCRows func(n *GoNet, bs *GoBatchScratch, impl int, src *rowsSrc, rows, want []int32)

// ForwardRows answers src's rows (heads by want: WantLogits, WantValue, WantBoth) in one batch: the C batch forward
// when the C forward is on (ORGANIC_GONET, darwin default), else ForwardBatch. Logits go to src.logits[r*O:r*O+nopt]
// and values to src.value[r], only for the heads wanted (the others are left as they were).
func (n *GoNet) ForwardRows(bs *GoBatchScratch, src *rowsSrc, rows, want []int32) {
	if len(rows) == 0 {
		return
	}
	if gonetImpl != GoNetGo && n.cw != nil && !gemmPlain && gonetCRows != nil {
		gonetCRows(n, bs, gonetImpl, src, rows, want)
		return
	}
	bs.rows = bs.rows[:0]
	T, O, K := src.T, src.O, src.deckK
	for b, r := range rows {
		i := int(r)
		br := GoBatchRow{TF: src.tf[i*T*TokNF : (i+1)*T*TokNF], TI: src.ti[i*T*TokNI : (i+1)*T*TokNI],
			NTok: int(src.ntok[i]), GF: src.gf[i*GloNF : (i+1)*GloNF], GI: src.gi[i*GloNI : (i+1)*GloNI],
			OI: src.oi[i*O*OptNI : (i+1)*O*OptNI], OF: src.of[i*O*OptNF : (i+1)*O*OptNF],
			NOpt: min(int(src.nopt[i]), O), Want: int(want[b]), Logits: src.logits[i*O : (i+1)*O]}
		if K > 0 && len(src.deckI) > 0 {
			br.DeckI, br.DeckN = src.deckI[i*K:(i+1)*K], src.deckN[i*K:(i+1)*K]
		}
		bs.rows = append(bs.rows, br)
	}
	n.ForwardBatch(bs, bs.rows)
	for b, r := range rows {
		if bs.rows[b].Want&WantValue != 0 {
			src.value[r] = bs.rows[b].Value
		}
	}
}

// ForwardBatch runs every row of rows (any mix of wants; rows with Want 0 are treated as WantBoth).
func (n *GoNet) ForwardBatch(sc *GoBatchScratch, rows []GoBatchRow) {
	B := len(rows)
	if B == 0 {
		return
	}
	d, A, nc := n.D, n.A, n.C
	T, H1, NO := 0, 0, 0 // tokens, trunk rows (tokens + one summary per position), options
	for b := range rows {
		r := &rows[b]
		if r.Want == 0 {
			r.Want = WantBoth
		}
		r.tokOff, r.hOff, r.optOff = T, H1, NO
		T += r.NTok
		H1 += r.NTok + 1
		if r.Want&WantLogits != 0 && r.NOpt > 0 {
			NO += r.NOpt
		}
	}
	// tokens: embeddings, then the token features' linear layer over every position's tokens at once
	sc.x = grow(sc.x, T*d)
	sc.tfc = grow(sc.tfc, T*TokNF)
	for b := range rows {
		r := &rows[b]
		copy(sc.tfc[r.tokOff*TokNF:], r.TF[:r.NTok*TokNF])
		for k := 0; k < r.NTok; k++ {
			t := r.TI[k*TokNI : (k+1)*TokNI]
			x := sc.x[(r.tokOff+k)*d : (r.tokOff+k+1)*d]
			cid := int(t[0])
			copy(x, row(n.card, cid, d, nc))
			addTo(x, row(n.zone, int(t[1]), d, n.vocab["zone.weight"]))
			c := int(t[2])
			if c > 1 {
				c = 1
			}
			addTo(x, row(n.ctrl, c, d, 2))
			addTo(x, row(n.stackKind, int(t[6]), d, n.vocab["stack_kind.weight"]))
			if t[3] > 0 {
				a := int(t[3]) - 1
				if a > A-1 {
					a = A - 1
				}
				addTo(x, row(n.ab, clampIdx(cid, nc)*A+a, d, nc*A))
			}
		}
	}
	linear(sc.x, sc.tfc, T, TokNF, n.tokLinW, d, n.tokLinB, true)
	// pointers read the embedding before any pointer is added
	sc.x0 = grow(sc.x0, T*d)
	copy(sc.x0, sc.x)
	ptr := func(W []float32, collect func(r *GoBatchRow, emit func(src, dst int))) {
		sc.ptrDst = sc.ptrDst[:0]
		sc.ptrIn = grow(sc.ptrIn, T*d)
		m := 0
		for b := range rows {
			r := &rows[b]
			collect(r, func(src, dst int) {
				if src >= 0 {
					copy(sc.ptrIn[m*d:(m+1)*d], sc.x0[(r.tokOff+src)*d:(r.tokOff+src+1)*d])
				} // else: points past the real tokens; reads zeros
				sc.ptrDst = append(sc.ptrDst, int32(r.tokOff+dst))
				m++
			})
		}
		if m == 0 {
			return
		}
		sc.ptrOut = grow(sc.ptrOut, m*d)
		linear(sc.ptrOut, sc.ptrIn, m, d, W, d, nil, false)
		for j, k := range sc.ptrDst {
			addTo(sc.x[int(k)*d:(int(k)+1)*d], sc.ptrOut[j*d:(j+1)*d])
		}
	}
	for _, pp := range [3]struct {
		col int
		W   []float32
	}{{4, n.ptrAtt}, {5, n.ptrBlk}, {7, n.ptrTgt}} {
		ptr(pp.W, func(r *GoBatchRow, emit func(src, dst int)) {
			for k := 0; k < r.NTok; k++ {
				p := int(r.TI[k*TokNI+pp.col])
				if p <= 0 {
					continue
				}
				src := p - 1
				if src >= r.NTok {
					src = -1
				}
				emit(src, k)
			}
		})
	}
	if n.incomingTarget != nil {
		ptr(n.incomingTarget, func(r *GoBatchRow, emit func(src, dst int)) {
			for k := 0; k < r.NTok; k++ {
				if target := int(r.TI[k*TokNI+7]) - 1; target >= 0 && target < r.NTok {
					emit(k, target)
				}
			}
		})
	}
	layerNorm(sc.x, T, d, n.tokNormW, n.tokNormB)
	// summary tokens: the globals' linear layer over every position at once, then each one's embeddings
	sc.gfc = grow(sc.gfc, B*GloNF)
	for b := range rows {
		copy(sc.gfc[b*GloNF:(b+1)*GloNF], rows[b].GF[:GloNF])
	}
	sc.g = grow(sc.g, B*d)
	linear(sc.g, sc.gfc, B, GloNF, n.gloLinW, d, n.gloLinB, false)
	sc.dkRow = sc.dkRow[:0]
	for b := range rows {
		r := &rows[b]
		g, gi := sc.g[b*d:(b+1)*d], r.GI
		addTo(g, row(n.decision, int(gi[0]), d, n.vocab["decision.weight"]))
		addTo(g, row(n.choice, int(gi[1]), d, n.vocab["choice.weight"]))
		addTo(g, row(n.step, int(gi[2]), d, n.vocab["step.weight"]))
		addTo(g, row(n.card, int(gi[3]), d, nc))
		if gi[4] > 0 {
			a := int(gi[4]) - 1
			if a > A-1 {
				a = A - 1
			}
			addTo(g, row(n.ab, clampIdx(int(gi[3]), nc)*A+a, d, nc*A))
		}
		ts := int(gi[5])
		if ts > 15 {
			ts = 15
		}
		addTo(g, row(n.tgtSlot, ts, d, 16))
	}
	if n.deck0W != nil { // exp 099: g += mlp(count-weighted mean of the list's card vectors), only when a list is given
		sc.dk = grow(sc.dk, B*d)
		m := 0
		for b := range rows {
			r := &rows[b]
			dk := sc.dk[m*d : (m+1)*d]
			var tot float32
			for k := 0; k < len(r.DeckI) && k < len(r.DeckN) && r.DeckI[k] != 0; k++ {
				c, w := row(n.card, int(r.DeckI[k]), d, nc), r.DeckN[k]
				for j := range dk {
					dk[j] += w * c[j]
				}
				tot += w
			}
			if tot > 0 {
				for j := range dk {
					dk[j] /= tot
				}
				sc.dkRow = append(sc.dkRow, int32(b))
				m++
			} else {
				clear(dk)
			}
		}
		if m > 0 {
			sc.dkH = grow(sc.dkH, m*d)
			linear(sc.dkH, sc.dk, m, d, n.deck0W, d, n.deck0B, false)
			gelu(sc.dkH)
			sc.dkO = grow(sc.dkO, m*d)
			gemmNT(m, d, d, sc.dkH, d, n.deck2W, d, 0, sc.dkO, d)
			for j, b := range sc.dkRow { // as linear(g, dkH, ..., acc): (g + W·h) + bias
				g := sc.g[int(b)*d : (int(b)+1)*d]
				addTo(g, sc.dkO[j*d:(j+1)*d])
				addTo(g, n.deck2B)
			}
		}
	}
	// the trunk over each position's [summary; tokens], stacked
	sc.h = grow(sc.h, H1*d)
	sc.segs = sc.segs[:0]
	for b := range rows {
		r := &rows[b]
		copy(sc.h[r.hOff*d:(r.hOff+1)*d], sc.g[b*d:(b+1)*d])
		copy(sc.h[(r.hOff+1)*d:(r.hOff+1+r.NTok)*d], sc.x[r.tokOff*d:(r.tokOff+r.NTok)*d])
		sc.segs = append(sc.segs, int32(r.hOff), int32(r.NTok+1))
	}
	for li := range n.lay {
		n.layerBatch(sc, &n.lay[li], H1)
	}
	layerNorm(sc.h, H1, d, n.outNormW, n.outNormB)
	// value head over the positions that want it
	sc.vRow = sc.vRow[:0]
	for b := range rows {
		if rows[b].Want&WantValue != 0 {
			sc.vRow = append(sc.vRow, int32(b))
		}
		rows[b].Value = 0
	}
	if mv := len(sc.vRow); mv > 0 {
		sc.vIn = grow(sc.vIn, mv*2*d)
		for j, b := range sc.vRow {
			r := &rows[b]
			in := sc.vIn[j*2*d : (j+1)*2*d]
			copy(in[:d], sc.h[r.hOff*d:(r.hOff+1)*d])
			if r.NTok > 0 {
				for k := 1; k <= r.NTok; k++ {
					addTo(in[d:], sc.h[(r.hOff+k)*d:(r.hOff+k+1)*d])
				}
				for i := d; i < 2*d; i++ {
					in[i] /= float32(r.NTok)
				}
			}
		}
		sc.vHid = grow(sc.vHid, mv*d)
		linear(sc.vHid, sc.vIn, mv, 2*d, n.v0W, d, n.v0B, false)
		gelu(sc.vHid)
		for j, b := range sc.vRow {
			hid := sc.vHid[j*d : (j+1)*d]
			v := n.v2B[0]
			for i := 0; i < d; i++ {
				v += n.v2W[i] * hid[i]
			}
			rows[b].Value = float32(math.Tanh(float64(v)))
		}
	}
	if NO > 0 {
		n.optionBatch(sc, rows, NO)
	}
}

// optionBatch: optionHead for every position that wants logits, its options stacked.
func (n *GoNet) optionBatch(sc *GoBatchScratch, rows []GoBatchRow, NO int) {
	d, A, nc := n.D, n.A, n.C
	sc.o = grow(sc.o, NO*d)
	sc.oSrc = grow(sc.oSrc, NO*d)
	sc.oTgt = grow(sc.oTgt, NO*d)
	sc.oAb = grow(sc.oAb, NO*d)
	sc.ofc = grow(sc.ofc, NO*OptNF)
	sc.hgW = grow(sc.hgW, len(rows)*d)
	sc.oRow = sc.oRow[:0]
	for b := range rows {
		r := &rows[b]
		if r.Want&WantLogits == 0 || r.NOpt <= 0 {
			continue
		}
		T := r.NTok
		hp := func(p int) []float32 { // token+1 indexing into the trunk's output; 0 = none
			if p <= 0 || p > T {
				return n.none
			}
			return sc.h[(r.hOff+p)*d : (r.hOff+p+1)*d]
		}
		copy(sc.ofc[r.optOff*OptNF:], r.OF[:r.NOpt*OptNF])
		for j := 0; j < r.NOpt; j++ {
			q := r.optOff + j
			oi := r.OI[j*OptNI : (j+1)*OptNI]
			copy(sc.oSrc[q*d:(q+1)*d], hp(int(oi[1])))
			copy(sc.oTgt[q*d:(q+1)*d], hp(int(oi[2])))
			if oi[3] > 0 {
				src := 0
				if oi[1] > 0 && int(oi[1])-1 < T {
					src = int(r.TI[(int(oi[1])-1)*TokNI])
				}
				a := int(oi[3]) - 1
				if a > A-1 {
					a = A - 1
				}
				copy(sc.oAb[q*d:(q+1)*d], row(n.ab, clampIdx(src, nc)*A+a, d, nc*A))
			}
			o := sc.o[q*d : (q+1)*d]
			copy(o, row(n.act, int(oi[0]), d, n.vocab["act.weight"]))
			addTo(o, row(n.mode, int(oi[4]), d, n.vocab["mode.weight"]))
			sc.oRow = append(sc.oRow, int32(b))
		}
		// score.0 on [o, hg]: the hg half is shared by the position's options
		hg, hw := sc.h[r.hOff*d:(r.hOff+1)*d], sc.hgW[b*d:(b+1)*d]
		for i := 0; i < d; i++ {
			w := n.sc0W[i*2*d+d : (i+1)*2*d]
			acc := n.sc0B[i]
			for k := 0; k < d; k++ {
				acc += w[k] * hg[k]
			}
			hw[i] = acc
		}
	}
	linear(sc.o, sc.ofc, NO, OptNF, n.optLinW, d, n.optLinB, true)
	linear(sc.o, sc.oSrc, NO, d, n.optSrc, d, nil, true)
	linear(sc.o, sc.oTgt, NO, d, n.optTgt, d, nil, true)
	linear(sc.o, sc.oAb, NO, d, n.optAb, d, nil, true)
	sc.oOut = grow(sc.oOut, NO*d)
	gemmNT(NO, d, d, sc.o, d, n.sc0W, 2*d, 0, sc.oOut, d)
	for q, b := range sc.oRow {
		r := &rows[b]
		hj := sc.oOut[q*d : (q+1)*d]
		addTo(hj, sc.hgW[int(b)*d:(int(b)+1)*d])
		gelu(hj)
		l := n.sc2B[0]
		for i := 0; i < d; i++ {
			l += n.sc2W[i] * hj[i]
		}
		if l < -30 || l != l {
			l = -30
		}
		r.Logits[q-r.optOff] = l
	}
}

// layerBatch: layer over the stacked trunk rows sc.h [H1×d]; attention stays within each position's segment.
func (n *GoNet) layerBatch(sc *GoBatchScratch, L *goLayer, H1 int) {
	d := n.D
	sc.y = grow(sc.y, H1*d)
	copy(sc.y, sc.h)
	layerNorm(sc.y, H1, d, L.n1w, L.n1b)
	sc.qkv = grow(sc.qkv, H1*3*d)
	linear(sc.qkv, sc.y, H1, d, L.inW, 3*d, L.inB, false)
	sc.tmp = grow(sc.tmp, H1*d)
	maxT := int32(0)
	for s := 1; s < len(sc.segs); s += 2 {
		maxT = max(maxT, sc.segs[s])
	}
	sc.att = grow(sc.att, int(maxT)*int(maxT))
	attnSegs(sc.qkv, sc.tmp, sc.att, sc.segs, n.H, d)
	linear(sc.h, sc.tmp, H1, d, L.outW, d, L.outB, true) // residual
	copy(sc.y, sc.h)
	layerNorm(sc.y, H1, d, L.n2w, L.n2b)
	sc.f = grow(sc.f, H1*n.FF)
	linear(sc.f, sc.y, H1, d, L.l1W, n.FF, L.l1B, false)
	gelu(sc.f)
	linear(sc.h, sc.f, H1, n.FF, L.l2W, d, L.l2B, true) // residual
}

// attnSegsGo: multi-head self-attention within each segment (start, length pairs in segs) of the stacked rows, as
// layer does for one position: qkv [rows×3d] in, the heads' outputs [rows×d] into out. att: scratch of len² floats.
func attnSegsGo(qkv, out, att []float32, segs []int32, H, d int) {
	dh := d / H
	scale := float32(1 / math.Sqrt(float64(dh)))
	for s := 0; s < len(segs); s += 2 {
		o, T1 := int(segs[s]), int(segs[s+1])
		a0 := att[:T1*T1]
		for hd := 0; hd < H; hd++ {
			q := qkv[o*3*d+hd*dh:]
			k := qkv[o*3*d+d+hd*dh:]
			v := qkv[o*3*d+2*d+hd*dh:]
			gemmNT(T1, T1, dh, q, 3*d, k, 3*d, 0, a0, T1)
			for r := 0; r < T1; r++ {
				a := a0[r*T1 : (r+1)*T1]
				mx := float32(math.Inf(-1))
				for i := range a {
					a[i] *= scale
					if a[i] > mx {
						mx = a[i]
					}
				}
				var sum float32
				for i := range a {
					a[i] = float32(math.Exp(float64(a[i] - mx)))
					sum += a[i]
				}
				for i := range a {
					a[i] /= sum
				}
			}
			gemmNN(T1, dh, T1, a0, T1, v, 3*d, 0, out[o*d+hd*dh:], d)
		}
	}
}
