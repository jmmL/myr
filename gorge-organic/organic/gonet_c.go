//go:build cgo

package organic

// Experiment 154: GoNet's forward as one C call (gonet_c.h), picked with ORGANIC_GONET=c|cloop|vec|vecblas (gonet.go).
// The weights are copied once into C memory at load (the C side keeps pointers to them, which cgo forbids for Go
// memory); the linear layers' weights are also stored transposed for the loop path. Each call passes the position's
// Go slices and the scratch's Go buffers for the length of the call only.

/*
#cgo CFLAGS: -O3
#cgo linux LDFLAGS: -lm
#cgo linux,amd64 CFLAGS: -march=x86-64-v3
#cgo darwin CFLAGS: -DGONET_ACCEL -DACCELERATE_NEW_LAPACK
#cgo darwin LDFLAGS: -framework Accelerate
// -ffp-contract=off isn't on cgo's flag allowlist, so GCC gets it as a pragma: no a*b+c fused into one FMA
#if defined(__x86_64__) && defined(__GNUC__) && !defined(__clang__)
#pragma GCC optimize ("fp-contract=off")
#endif
#include "gonet_c.h"
#include "gonet_rows.h"
*/
import "C"

import (
	"os"
	"runtime"
	"unsafe"
)

type gonetCNet struct {
	w     *C.gonet_w
	alloc []unsafe.Pointer
}

func init() {
	// exp 245/274: on linux/amd64 the whole C forward is built for x86-64-v3 (AVX2, FMA, BMI2) with no FMA contraction
	// (-ffp-contract=off keeps a*b+c rounded twice, as in Go). A CPU without those instructions keeps the Go forward.
	if !gonetCPUOK() {
		if gonetImpl != GoNetGo {
			println("organic: this CPU lacks x86-64-v3 (AVX2/FMA/BMI2), so ORGANIC_GONET=" + os.Getenv("ORGANIC_GONET") + " runs the Go forward")
		}
		gonetImpl = GoNetGo
		return
	}
	// exp 303: 512-bit vectors in the vec mode, the same bits, off by default
	if os.Getenv("ORGANIC_AVX512") == "1" && C.gz_set(1) == 0 {
		println("organic: this CPU lacks AVX-512, so ORGANIC_AVX512=1 changes nothing")
	}
	gonetCLoad = gonetLoadC
	gonetCForward = gonetForwardC
	gonetCRows = gonetRowsC
	// exp 154 verdict (16 Dec): on the Mac the one-call forward with Accelerate is 1.87x per network step and 1.33x
	// per searched pair, so it is the default there; ORGANIC_GONET=go keeps the old path. Linux keeps go until a
	// Kaggle CPU bench says otherwise.
	if runtime.GOOS == "darwin" && os.Getenv("ORGANIC_GONET") == "" {
		gonetImpl = GoNetC
	}
}

func gonetLoadC(n *GoNet) {
	if len(n.lay) > C.GONET_MAXL || len(n.all) == 0 {
		return
	}
	cn := &gonetCNet{}
	alloc := func(floats int) unsafe.Pointer {
		p := C.malloc(C.size_t(4 * max(floats, 1)))
		cn.alloc = append(cn.alloc, p)
		return p
	}
	base := alloc(len(n.all))
	all := unsafe.Slice((*float32)(base), len(n.all))
	copy(all, n.all)
	at := func(s []float32) *C.float { // the C copy of a tensor (a slice of n.all)
		if s == nil {
			return nil
		}
		off := (uintptr(unsafe.Pointer(&s[0])) - uintptr(unsafe.Pointer(&n.all[0]))) / 4
		return (*C.float)(unsafe.Pointer(&all[off]))
	}
	tr := func(W []float32, rows, cols, from, k int) *C.float { // rows x k block of W[rows x cols] from column from, transposed
		if W == nil {
			return nil
		}
		p := alloc(rows * k)
		t := unsafe.Slice((*float32)(p), rows*k)
		for j := 0; j < rows; j++ {
			for i := 0; i < k; i++ {
				t[i*rows+j] = W[j*cols+from+i]
			}
		}
		return (*C.float)(p)
	}
	w := (*C.gonet_w)(alloc(int(unsafe.Sizeof(C.gonet_w{})+3) / 4))
	*w = C.gonet_w{}
	d, ff := n.D, n.FF
	w.D, w.H, w.FF, w.A, w.C, w.L = C.int(d), C.int(n.H), C.int(ff), C.int(n.A), C.int(n.C), C.int(len(n.lay))
	w.tokNF, w.tokNI, w.gloNF, w.gloNI, w.optNF, w.optNI = TokNF, TokNI, GloNF, GloNI, OptNF, OptNI
	v := n.vocab
	w.nzone, w.nstack, w.ndec = C.int(v["zone.weight"]), C.int(v["stack_kind.weight"]), C.int(v["decision.weight"])
	w.nchoice, w.nstep = C.int(v["choice.weight"]), C.int(v["step.weight"])
	w.nact, w.nmode = C.int(v["act.weight"]), C.int(v["mode.weight"])
	w.card, w.ab, w.none, w.zone, w.ctrl, w.stack = at(n.card), at(n.ab), at(n.none), at(n.zone), at(n.ctrl), at(n.stackKind)
	w.tokLinT, w.tokLinB = tr(n.tokLinW, d, TokNF, 0, TokNF), at(n.tokLinB)
	w.ptrT[0], w.ptrT[1], w.ptrT[2] = tr(n.ptrAtt, d, d, 0, d), tr(n.ptrBlk, d, d, 0, d), tr(n.ptrTgt, d, d, 0, d)
	w.incT = tr(n.incomingTarget, d, d, 0, d)
	w.tokNormW, w.tokNormB = at(n.tokNormW), at(n.tokNormB)
	w.gloLinT, w.gloLinB = tr(n.gloLinW, d, GloNF, 0, GloNF), at(n.gloLinB)
	w.decision, w.choice, w.step, w.tgtSlot = at(n.decision), at(n.choice), at(n.step), at(n.tgtSlot)
	w.outNormW, w.outNormB = at(n.outNormW), at(n.outNormB)
	w.act, w.mode = at(n.act), at(n.mode)
	w.optLinT, w.optLinB = tr(n.optLinW, d, OptNF, 0, OptNF), at(n.optLinB)
	w.optSrcT, w.optTgtT, w.optAbT = tr(n.optSrc, d, d, 0, d), tr(n.optTgt, d, d, 0, d), tr(n.optAb, d, d, 0, d)
	w.sc0aT, w.sc0hT, w.sc0B = tr(n.sc0W, d, 2*d, 0, d), tr(n.sc0W, d, 2*d, d, d), at(n.sc0B)
	w.sc2W, w.sc2B = at(n.sc2W), at(n.sc2B)
	w.v0T, w.v0B, w.v2W, w.v2B = tr(n.v0W, d, 2*d, 0, 2*d), at(n.v0B), at(n.v2W), at(n.v2B)
	if n.deck0W != nil {
		w.deck0T, w.deck0B = tr(n.deck0W, d, d, 0, d), at(n.deck0B)
		w.deck2T, w.deck2B = tr(n.deck2W, d, d, 0, d), at(n.deck2B)
	}
	for i := range n.lay {
		L := &n.lay[i]
		w.lay[i] = C.gonet_layer{
			n1w: at(L.n1w), n1b: at(L.n1b), inT: tr(L.inW, 3*d, d, 0, d), inB: at(L.inB),
			outT: tr(L.outW, d, d, 0, d), outB: at(L.outB), n2w: at(L.n2w), n2b: at(L.n2b),
			l1T: tr(L.l1W, ff, d, 0, d), l1B: at(L.l1B), l2T: tr(L.l2W, d, ff, 0, ff), l2B: at(L.l2B),
		}
	}
	cn.w = w
	n.cw = unsafe.Pointer(cn)
	runtime.SetFinalizer(n, func(n *GoNet) {
		for _, p := range cn.alloc {
			C.free(p)
		}
	})
}

// gonetCMode: the C mode of a forward; gonet_mode (gonet_c.h) falls back where a build lacks Accelerate or vectors.
func gonetCMode(impl int) C.int {
	switch impl {
	case GoNetCLoop:
		return C.GONET_LOOP
	case GoNetCVec:
		return C.GONET_VEC
	case GoNetCVecBlas:
		return C.GONET_VBLAS
	}
	return C.GONET_BLAS
}

func f32p(s []float32) *C.float {
	if len(s) == 0 {
		return nil
	}
	return (*C.float)(unsafe.Pointer(&s[0]))
}

func i32p(s []int32) *C.int32_t {
	if len(s) == 0 {
		return nil
	}
	return (*C.int32_t)(unsafe.Pointer(&s[0]))
}

func gonetForwardC(n *GoNet, sc *GoScratch, impl, want int, tf []float32, ti []int32, ntok int, gf []float32,
	gi []int32, oi []int32, of []float32, nopt int, deckI []int32, deckN []float32, logits []float32) float32 {
	cn := (*gonetCNet)(n.cw)
	need := int(C.gonet_buf_floats(cn.w, C.int(ntok), C.int(nopt)))
	if cap(sc.cbuf) < need {
		sc.cbuf = make([]float32, need+need/4)
	}
	if cap(sc.crow) < max(ntok, 1) {
		sc.crow = make([]int32, max(ntok, 1)+16)
	}
	mode := gonetCMode(impl)
	deckK := min(len(deckI), len(deckN))
	if n.deck0W == nil {
		deckK = 0
	}
	if nopt > len(logits) {
		nopt = len(logits)
	}
	defer runtime.KeepAlive(n) // its finalizer frees the arrays cn.w points at
	return float32(C.gonet_forward(cn.w, mode, C.int(want), f32p(tf), i32p(ti), C.int(ntok), f32p(gf), i32p(gi),
		i32p(oi), f32p(of), C.int(nopt), i32p(deckI[:deckK]), f32p(deckN[:deckK]), C.int(deckK), f32p(logits),
		f32p(sc.cbuf[:cap(sc.cbuf)]), i32p(sc.crow[:cap(sc.crow)])))
}

// gonetRowsC: the rows of src picked by rows (heads by want) through gonet_forward_rows (exp 252).
func gonetRowsC(n *GoNet, bs *GoBatchScratch, impl int, src *rowsSrc, rows, want []int32) {
	cn := (*gonetCNet)(n.cw)
	var Tt, H1, NO, maxT1 int
	for b, r := range rows {
		T := int(src.ntok[r])
		Tt += T
		H1 += T + 1
		maxT1 = max(maxT1, T+1)
		if want[b]&WantLogits != 0 {
			NO += max(min(int(src.nopt[r]), src.O), 0)
		}
	}
	need := int(C.gonet_rows_floats(cn.w, C.size_t(Tt), C.size_t(H1), C.size_t(NO), C.size_t(maxT1), C.size_t(len(rows))))
	if cap(bs.cbuf) < need {
		bs.cbuf = make([]float32, need+need/4)
	}
	if ni := 5*len(rows) + Tt + 8; cap(bs.cint) < ni {
		bs.cint = make([]int32, ni+ni/4)
	}
	mode := gonetCMode(impl)
	deckK := src.deckK
	if n.deck0W == nil || len(src.deckI) == 0 {
		deckK = 0
	}
	// the struct is Go memory holding Go pointers: cgo allows that only while what they point at is pinned
	var pin runtime.Pinner
	defer pin.Unpin()
	for _, f := range [][]float32{src.tf, src.gf, src.of, src.logits, src.value, src.deckN} {
		if len(f) > 0 {
			pin.Pin(&f[0])
		}
	}
	for _, x := range [][]int32{rows, want, src.ti, src.gi, src.oi, src.ntok, src.nopt, src.deckI} {
		if len(x) > 0 {
			pin.Pin(&x[0])
		}
	}
	in := C.gonet_rows_in{n: C.int(len(rows)), T: C.int(src.T), O: C.int(src.O), deckK: C.int(deckK),
		rows: i32p(rows), want: i32p(want), tf: f32p(src.tf), gf: f32p(src.gf), of: f32p(src.of), ti: i32p(src.ti),
		gi: i32p(src.gi), oi: i32p(src.oi), ntok: i32p(src.ntok), nopt: i32p(src.nopt), logits: f32p(src.logits),
		value: f32p(src.value)}
	if deckK > 0 {
		in.deckI, in.deckN = i32p(src.deckI), f32p(src.deckN)
	}
	C.gonet_forward_rows(cn.w, mode, &in, f32p(bs.cbuf[:cap(bs.cbuf)]), i32p(bs.cint[:cap(bs.cint)]))
	runtime.KeepAlive(n) // its finalizer frees the arrays cn.w points at
}
