package organic

// The organic model's forward pass in Go (experiment 069): the same function as mtg-rl/organic/model.py's
// Model.forward in eval mode, for one encoded position at a time, so a search can value a leaf without a round
// trip to Python. Weights come from organic/export_go.py (.orgw): the card encoder's output (card and
// card-ability vectors depend only on the weights) is exported as tables, and everything after it runs here.
// Matrix products use gemm (Accelerate on darwin, OpenBLAS with the openblas build tag, plain Go elsewhere); a position is run at its real token count,
// so there is no padding. Read-only after LoadGoNet: one GoNet serves every slot, each with its own GoScratch.

import (
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"os"
)

type goLayer struct {
	n1w, n1b, inW, inB, outW, outB, n2w, n2b, l1W, l1B, l2W, l2B []float32
}

// GoNet holds an exported organic model.
type GoNet struct {
	D, H, FF, A, C                             int
	card, ab, none                             []float32
	zone, ctrl, stackKind, tokLinW, tokLinB    []float32
	ptrAtt, ptrBlk, ptrTgt, tokNormW, tokNormB []float32
	gloLinW, gloLinB, decision, choice, step   []float32
	tgtSlot, outNormW, outNormB                []float32
	act, mode, optLinW, optLinB, optSrc        []float32
	optTgt, optAb, sc0W, sc0B, sc2W, sc2B      []float32
	v0W, v0B, v2W, v2B                         []float32
	lay                                        []goLayer
	vocab                                      map[string]int // rows of each embedding table (bounds checks)
}

type orgwHeader struct {
	Cfg struct {
		D         int `json:"d"`
		Layers    int `json:"layers"`
		Heads     int `json:"heads"`
		FF        int `json:"ff"`
		Abilities int `json:"abilities"`
	} `json:"cfg"`
	Tensors map[string][2]json.RawMessage `json:"tensors"`
}

// LoadGoNet reads an .orgw file written by organic/export_go.py.
func LoadGoNet(path string) (*GoNet, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	if len(raw) < 10 || string(raw[:6]) != "ORGW1\n" {
		return nil, errors.New("gonet: not an ORGW1 file: " + path)
	}
	hl := int(binary.LittleEndian.Uint32(raw[6:10]))
	var hdr orgwHeader
	if err := json.Unmarshal(raw[10:10+hl], &hdr); err != nil {
		return nil, fmt.Errorf("gonet: header: %w", err)
	}
	data := raw[10+hl:]
	all := make([]float32, len(data)/4)
	for i := range all {
		all[i] = math.Float32frombits(binary.LittleEndian.Uint32(data[4*i:]))
	}
	n := &GoNet{D: hdr.Cfg.D, H: hdr.Cfg.Heads, FF: hdr.Cfg.FF, A: hdr.Cfg.Abilities, vocab: map[string]int{}}
	var missing []string
	get := func(name string, want ...int) []float32 {
		t, ok := hdr.Tensors[name]
		if !ok {
			missing = append(missing, name)
			return nil
		}
		var off int
		var shape []int
		_ = json.Unmarshal(t[0], &off)
		_ = json.Unmarshal(t[1], &shape)
		size := 1
		for _, s := range shape {
			size *= s
		}
		if len(want) > 0 && (len(shape) != len(want) || func() bool {
			for i := range want {
				if want[i] >= 0 && want[i] != shape[i] {
					return true
				}
			}
			return false
		}()) {
			missing = append(missing, fmt.Sprintf("%s shape %v want %v", name, shape, want))
		}
		if len(shape) > 0 {
			n.vocab[name] = shape[0]
		}
		return all[off : off+size]
	}
	d, ff := n.D, n.FF
	n.card = get("card", -1, d)
	n.C = n.vocab["card"]
	n.ab = get("ab", n.C*n.A, d)
	n.none = get("none", d)
	n.zone, n.ctrl, n.stackKind = get("zone.weight", -1, d), get("ctrl.weight", -1, d), get("stack_kind.weight", -1, d)
	n.tokLinW, n.tokLinB = get("tok_lin.weight", d, TokNF), get("tok_lin.bias", d)
	n.ptrAtt, n.ptrBlk, n.ptrTgt = get("ptr_att.weight", d, d), get("ptr_blk.weight", d, d), get("ptr_tgt.weight", d, d)
	n.tokNormW, n.tokNormB = get("tok_norm.weight", d), get("tok_norm.bias", d)
	n.gloLinW, n.gloLinB = get("glo_lin.weight", d, GloNF), get("glo_lin.bias", d)
	n.decision, n.choice = get("decision.weight", -1, d), get("choice.weight", -1, d)
	n.step, n.tgtSlot = get("step.weight", -1, d), get("tgt_slot.weight", -1, d)
	for l := 0; l < hdr.Cfg.Layers; l++ {
		p := fmt.Sprintf("trunk.layers.%d.", l)
		n.lay = append(n.lay, goLayer{
			n1w: get(p+"norm1.weight", d), n1b: get(p+"norm1.bias", d),
			inW: get(p+"self_attn.in_proj_weight", 3*d, d), inB: get(p+"self_attn.in_proj_bias", 3*d),
			outW: get(p+"self_attn.out_proj.weight", d, d), outB: get(p+"self_attn.out_proj.bias", d),
			n2w: get(p+"norm2.weight", d), n2b: get(p+"norm2.bias", d),
			l1W: get(p+"linear1.weight", ff, d), l1B: get(p+"linear1.bias", ff),
			l2W: get(p+"linear2.weight", d, ff), l2B: get(p+"linear2.bias", d),
		})
	}
	n.outNormW, n.outNormB = get("out_norm.weight", d), get("out_norm.bias", d)
	n.act, n.mode = get("act.weight", -1, d), get("mode.weight", -1, d)
	n.optLinW, n.optLinB = get("opt_lin.weight", d, OptNF), get("opt_lin.bias", d)
	n.optSrc, n.optTgt, n.optAb = get("opt_src.weight", d, d), get("opt_tgt.weight", d, d), get("opt_ab.weight", d, d)
	n.sc0W, n.sc0B, n.sc2W, n.sc2B = get("score.0.weight", d, 2*d), get("score.0.bias", d), get("score.2.weight", 1, d), get("score.2.bias", 1)
	n.v0W, n.v0B, n.v2W, n.v2B = get("value.0.weight", d, 2*d), get("value.0.bias", d), get("value.2.weight", 1, d), get("value.2.bias", 1)
	if len(missing) > 0 {
		return nil, fmt.Errorf("gonet: %s: missing or misshapen tensors %v", path, missing)
	}
	if d%n.H != 0 {
		return nil, errors.New("gonet: width not divisible by heads")
	}
	return n, nil
}

// GoScratch is one caller's working memory (not safe to share between goroutines).
type GoScratch struct {
	x, x0, h, y, qkv, att, f, tmp, ptrIn, ptrOut []float32
	o, oSrc, oTgt, oAb, oIn, oOut, hid, hgW      []float32
	ptrRow                                       []int32
}

func grow(s []float32, n int) []float32 {
	if cap(s) < n {
		return make([]float32, n)
	}
	s = s[:n]
	for i := range s {
		s[i] = 0
	}
	return s
}

func row(tbl []float32, i, d, rows int) []float32 {
	if i < 0 {
		i = 0
	}
	if i >= rows {
		i = rows - 1
	}
	return tbl[i*d : (i+1)*d]
}

func addTo(dst, src []float32) {
	src = src[:len(dst)]
	for i := range dst {
		dst[i] += src[i]
	}
}

func layerNorm(x []float32, m, d int, w, b []float32) {
	for r := 0; r < m; r++ {
		v := x[r*d : (r+1)*d]
		var mu float64
		for _, a := range v {
			mu += float64(a)
		}
		mu /= float64(d)
		var vr float64
		for _, a := range v {
			e := float64(a) - mu
			vr += e * e
		}
		inv := 1 / math.Sqrt(vr/float64(d)+1e-5)
		for i := range v {
			v[i] = float32((float64(v[i])-mu)*inv)*w[i] + b[i]
		}
	}
}

// gelu: exact GELU, x·(1+erf(x/√2))/2, with erf from erf32 (a few float32 ulps from math.Erf).
func gelu(x []float32) {
	for i, a := range x {
		x[i] = 0.5 * a * (1 + erf32(a*0.70710678118654752))
	}
}

// erf32 is the float32 rational approximation of erf used by Eigen and XLA (|x| clamped at 4, where erf is ±1 in
// float32): no exp, accurate to a few ulps.
func erf32(x float32) float32 {
	if x > 4 {
		x = 4
	} else if x < -4 {
		x = -4
	}
	x2 := x * x
	p := x2*-2.72614225801306e-10 + 2.77068142495902e-08
	p = x2*p + -2.10102402082508e-06
	p = x2*p + -5.69250639462346e-05
	p = x2*p + -7.34990630326855e-04
	p = x2*p + -2.95459980854025e-03
	p = x2*p + -1.60960333262415e-02
	p = x * p
	q := x2*-1.45660718464996e-05 + -2.13374055278905e-04
	q = x2*q + -1.68282697438203e-03
	q = x2*q + -7.37332916720468e-03
	q = x2*q + -1.42647390514189e-02
	return p / q
}

// linear: out[m×n] (+)= x[m×k] · W[n×k]ᵀ (+ b). acc keeps out's contents (adds to it).
func linear(out, x []float32, m, k int, W []float32, n int, b []float32, acc bool) {
	if m == 0 {
		return
	}
	beta := float32(0)
	if acc {
		beta = 1
	}
	gemmNT(m, n, k, x, k, W, k, beta, out, n)
	if b != nil {
		for r := 0; r < m; r++ {
			addTo(out[r*n:(r+1)*n], b)
		}
	}
}

// Forward runs one encoded position (Buffers row layout, ntok real tokens, nopt real options) and writes the option
// logits (clamped below at -30, as the Python bridge does) into logits[:nopt]. Returns the value (tanh, for the
// deciding seat).
func (n *GoNet) Forward(sc *GoScratch, tf []float32, ti []int32, ntok int, gf []float32, gi []int32,
	oi []int32, of []float32, nopt int, logits []float32) float32 {
	d, A := n.D, n.A
	T := ntok
	nc := n.C
	// tokens
	sc.x = grow(sc.x, T*d)
	for k := 0; k < T; k++ {
		t := ti[k*TokNI : (k+1)*TokNI]
		x := sc.x[k*d : (k+1)*d]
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
	linear(sc.x, tf, T, TokNF, n.tokLinW, d, n.tokLinB, true)
	// pointers (token+1, 0 none) read the embedding before any pointer is added
	sc.x0 = grow(sc.x0, T*d)
	copy(sc.x0, sc.x)
	for _, pp := range [3]struct {
		col int
		W   []float32
	}{{4, n.ptrAtt}, {5, n.ptrBlk}, {7, n.ptrTgt}} {
		sc.ptrRow = sc.ptrRow[:0]
		sc.ptrIn = grow(sc.ptrIn, T*d)
		m := 0
		for k := 0; k < T; k++ {
			p := int(ti[k*TokNI+pp.col])
			if p <= 0 {
				continue
			}
			if p-1 < T {
				copy(sc.ptrIn[m*d:(m+1)*d], sc.x0[(p-1)*d:p*d])
			} // else: points past the real tokens (not produced by encode.go); reads zeros
			sc.ptrRow = append(sc.ptrRow, int32(k))
			m++
		}
		if m == 0 {
			continue
		}
		sc.ptrOut = grow(sc.ptrOut, m*d)
		linear(sc.ptrOut, sc.ptrIn, m, d, pp.W, d, nil, false)
		for j, k := range sc.ptrRow {
			addTo(sc.x[int(k)*d:(int(k)+1)*d], sc.ptrOut[j*d:(j+1)*d])
		}
	}
	layerNorm(sc.x, T, d, n.tokNormW, n.tokNormB)
	// summary token, then the trunk over [summary; tokens]
	T1 := T + 1
	sc.h = grow(sc.h, T1*d)
	g := sc.h[:d]
	linear(g, gf, 1, GloNF, n.gloLinW, d, n.gloLinB, false)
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
	copy(sc.h[d:], sc.x)
	for li := range n.lay {
		n.layer(sc, &n.lay[li], T1)
	}
	layerNorm(sc.h, T1, d, n.outNormW, n.outNormB)
	hg := sc.h[:d]
	// value: tanh(mlp([hg, mean of token rows]))
	sc.oIn = grow(sc.oIn, 2*d)
	copy(sc.oIn[:d], hg)
	if T > 0 {
		for k := 1; k < T1; k++ {
			addTo(sc.oIn[d:], sc.h[k*d:(k+1)*d])
		}
		for i := d; i < 2*d; i++ {
			sc.oIn[i] /= float32(T)
		}
	}
	sc.hid = grow(sc.hid, d)
	linear(sc.hid, sc.oIn, 1, 2*d, n.v0W, d, n.v0B, false)
	gelu(sc.hid)
	v := n.v2B[0]
	for i := 0; i < d; i++ {
		v += n.v2W[i] * sc.hid[i]
	}
	value := float32(math.Tanh(float64(v)))
	// options: kind, mode, flags, the card it uses, what it points at, the ability it activates
	if nopt <= 0 {
		return value
	}
	sc.o = grow(sc.o, nopt*d)
	sc.oSrc = grow(sc.oSrc, nopt*d)
	sc.oTgt = grow(sc.oTgt, nopt*d)
	sc.oAb = grow(sc.oAb, nopt*d)
	hp := func(p int) []float32 { // token+1 indexing into the trunk's output; 0 = none
		if p <= 0 || p > T {
			return n.none
		}
		return sc.h[p*d : (p+1)*d]
	}
	for j := 0; j < nopt; j++ {
		r := oi[j*OptNI : (j+1)*OptNI]
		copy(sc.oSrc[j*d:(j+1)*d], hp(int(r[1])))
		copy(sc.oTgt[j*d:(j+1)*d], hp(int(r[2])))
		if r[3] > 0 {
			src := 0 // the card the option uses (0 none)
			if r[1] > 0 && int(r[1])-1 < T {
				src = int(ti[(int(r[1])-1)*TokNI])
			}
			a := int(r[3]) - 1
			if a > A-1 {
				a = A - 1
			}
			copy(sc.oAb[j*d:(j+1)*d], row(n.ab, clampIdx(src, nc)*A+a, d, nc*A))
		}
		o := sc.o[j*d : (j+1)*d]
		copy(o, row(n.act, int(r[0]), d, n.vocab["act.weight"]))
		addTo(o, row(n.mode, int(r[4]), d, n.vocab["mode.weight"]))
	}
	linear(sc.o, of, nopt, OptNF, n.optLinW, d, n.optLinB, true)
	linear(sc.o, sc.oSrc, nopt, d, n.optSrc, d, nil, true)
	linear(sc.o, sc.oTgt, nopt, d, n.optTgt, d, nil, true)
	linear(sc.o, sc.oAb, nopt, d, n.optAb, d, nil, true)
	// score.0 on [o, hg]: the hg half is shared by every option
	sc.hgW = grow(sc.hgW, d)
	for i := 0; i < d; i++ {
		w := n.sc0W[i*2*d+d : (i+1)*2*d]
		acc := n.sc0B[i]
		for k := 0; k < d; k++ {
			acc += w[k] * hg[k]
		}
		sc.hgW[i] = acc
	}
	sc.oOut = grow(sc.oOut, nopt*d)
	gemmNT(nopt, d, d, sc.o, d, n.sc0W, 2*d, 0, sc.oOut, d) // first d columns of each score.0 row
	for j := 0; j < nopt; j++ {
		hj := sc.oOut[j*d : (j+1)*d]
		addTo(hj, sc.hgW)
		gelu(hj)
		l := n.sc2B[0]
		for i := 0; i < d; i++ {
			l += n.sc2W[i] * hj[i]
		}
		if l < -30 || l != l {
			l = -30
		}
		logits[j] = l
	}
	return value
}

// layer: one pre-norm encoder layer (self-attention, then GELU feed-forward), in place on sc.h [T1×d].
func (n *GoNet) layer(sc *GoScratch, L *goLayer, T1 int) {
	d, H := n.D, n.H
	dh := d / H
	sc.y = grow(sc.y, T1*d)
	copy(sc.y, sc.h)
	layerNorm(sc.y, T1, d, L.n1w, L.n1b)
	sc.qkv = grow(sc.qkv, T1*3*d)
	linear(sc.qkv, sc.y, T1, d, L.inW, 3*d, L.inB, false)
	sc.att = grow(sc.att, T1*T1)
	sc.tmp = grow(sc.tmp, T1*d)
	scale := float32(1 / math.Sqrt(float64(dh)))
	for hd := 0; hd < H; hd++ {
		q := sc.qkv[hd*dh:]
		k := sc.qkv[d+hd*dh:]
		v := sc.qkv[2*d+hd*dh:]
		gemmNT(T1, T1, dh, q, 3*d, k, 3*d, 0, sc.att, T1) // scores = Q Kᵀ
		for r := 0; r < T1; r++ {
			a := sc.att[r*T1 : (r+1)*T1]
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
		gemmNN(T1, dh, T1, sc.att, T1, v, 3*d, 0, sc.tmp[hd*dh:], d) // weights · V into this head's columns
	}
	linear(sc.h, sc.tmp, T1, d, L.outW, d, L.outB, true) // residual
	copy(sc.y, sc.h)
	layerNorm(sc.y, T1, d, L.n2w, L.n2b)
	sc.f = grow(sc.f, T1*n.FF)
	linear(sc.f, sc.y, T1, d, L.l1W, n.FF, L.l1B, false)
	gelu(sc.f)
	linear(sc.h, sc.f, T1, n.FF, L.l2W, d, L.l2B, true) // residual
}

func clampIdx(i, n int) int {
	if i < 0 {
		return 0
	}
	if i >= n {
		return n - 1
	}
	return i
}
