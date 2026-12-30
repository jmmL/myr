//go:build js && wasm && kern

package organic

// The browser build's GoNet: the whole forward runs in the engine's C (gonet_c.h, gonet_rows.h, explicit vectors), in a
// second WebAssembly module that shares Go's memory. There is no cgo on wasm, so this mirrors gonet_c.go by hand:
// the C structs hold 32-bit addresses (Go's pointers are 8 bytes), the weights are Go slices the net keeps alive (Go's
// heap does not move), and the module's stack is a Go buffer (its default would sit inside Go's memory).
// ORGANIC_WASM_CHECK=1 also runs the Go forward on every row and logs the largest difference seen.

import (
	"fmt"
	"math"
	"os"
	"syscall/js"
	"unsafe"
)

type webW struct {
	ints [19]int32
	p    [42]uint32
	lay  [GONET_WEB_LAYERS][12]uint32
}

const GONET_WEB_LAYERS = 8

type webRows struct {
	n, T, O, deckK                int32
	rows, want                    uint32
	tf, gf, of, deckN             uint32
	ti, gi, oi, ntok, nopt, deckI uint32
	logits, value                 uint32
}

type webNet struct {
	w    webW
	keep [][]float32
}

//go:wasmimport kern wsize
func kernWSize() int32

//go:wasmimport kern insize
func kernInSize() int32

//go:wasmimport kern bufsize
func kernBufSize(w unsafe.Pointer, T, nopt int32) int32

//go:wasmimport kern rowsize
func kernRowSize(w unsafe.Pointer, Tt, H1, NO, maxT1, n int32) int32

//go:wasmimport kern fwd
func kernFwd(w unsafe.Pointer, want int32, tf, ti unsafe.Pointer, T int32, gf, gi, oi, of unsafe.Pointer, nopt int32,
	deckI, deckN unsafe.Pointer, deckK int32, logits, buf, rows unsafe.Pointer) float32

//go:wasmimport kern fwdrows
func kernFwdRows(w, in, buf, ibuf unsafe.Pointer)

var webStack = make([]byte, 512<<10)

var webCheck = os.Getenv("ORGANIC_WASM_CHECK") == "1"

func init() {
	if int(kernWSize()) != int(unsafe.Sizeof(webW{})) || int(kernInSize()) != int(unsafe.Sizeof(webRows{})) {
		panic(fmt.Sprintf("gonet web: struct sizes differ (w %d/%d, rows %d/%d)", kernWSize(), unsafe.Sizeof(webW{}),
			kernInSize(), unsafe.Sizeof(webRows{})))
	}
	top := (uintptr(unsafe.Pointer(&webStack[0])) + uintptr(len(webStack))) &^ 15
	js.Global().Get("gorgeKern").Get("__stack_pointer").Set("value", int(top))
	gonetCLoad = webLoad
	gonetCForward = webForward
	gonetCRows = webForwardRows
	gonetImpl = GoNetCVec
}

func addr[T any](s []T) unsafe.Pointer {
	if len(s) == 0 {
		return nil
	}
	return unsafe.Pointer(&s[0])
}

func a32[T any](s []T) uint32 { return uint32(uintptr(addr(s))) }

// webLoad lays the weights out as gonet_c.go's gonetLoadC does: linear layers transposed (in x out).
func webLoad(n *GoNet) {
	if len(n.lay) > GONET_WEB_LAYERS || len(n.all) == 0 {
		return
	}
	cn := &webNet{}
	at := func(s []float32) uint32 { // a tensor as it is (a slice of n.all, which the net keeps)
		return a32(s)
	}
	tr := func(W []float32, rows, cols, from, k int) uint32 { // rows x k block of W[rows x cols] from column from, transposed
		if W == nil {
			return 0
		}
		t := make([]float32, rows*k)
		for j := 0; j < rows; j++ {
			for i := 0; i < k; i++ {
				t[i*rows+j] = W[j*cols+from+i]
			}
		}
		cn.keep = append(cn.keep, t)
		return a32(t)
	}
	d, ff, v := n.D, n.FF, n.vocab
	w := &cn.w
	w.ints = [19]int32{int32(d), int32(n.H), int32(ff), int32(n.A), int32(n.C), int32(len(n.lay)), TokNF, TokNI, GloNF,
		GloNI, OptNF, OptNI, int32(v["zone.weight"]), int32(v["stack_kind.weight"]), int32(v["decision.weight"]),
		int32(v["choice.weight"]), int32(v["step.weight"]), int32(v["act.weight"]), int32(v["mode.weight"])}
	p := []uint32{at(n.card), at(n.ab), at(n.none), at(n.zone), at(n.ctrl), at(n.stackKind),
		tr(n.tokLinW, d, TokNF, 0, TokNF), at(n.tokLinB), tr(n.ptrAtt, d, d, 0, d), tr(n.ptrBlk, d, d, 0, d),
		tr(n.ptrTgt, d, d, 0, d), tr(n.incomingTarget, d, d, 0, d), at(n.tokNormW), at(n.tokNormB),
		tr(n.gloLinW, d, GloNF, 0, GloNF), at(n.gloLinB), at(n.decision), at(n.choice), at(n.step), at(n.tgtSlot),
		at(n.outNormW), at(n.outNormB),
		at(n.act), at(n.mode), tr(n.optLinW, d, OptNF, 0, OptNF), at(n.optLinB), tr(n.optSrc, d, d, 0, d),
		tr(n.optTgt, d, d, 0, d), tr(n.optAb, d, d, 0, d),
		tr(n.sc0W, d, 2*d, 0, d), tr(n.sc0W, d, 2*d, d, d), at(n.sc0B), at(n.sc2W), at(n.sc2B),
		tr(n.v0W, d, 2*d, 0, 2*d), at(n.v0B), at(n.v2W), at(n.v2B),
		0, 0, 0, 0}
	if n.deck0W != nil {
		p[38], p[39] = tr(n.deck0W, d, d, 0, d), at(n.deck0B)
		p[40], p[41] = tr(n.deck2W, d, d, 0, d), at(n.deck2B)
	}
	copy(w.p[:], p)
	if len(p) != len(w.p) {
		panic("gonet web: weight list")
	}
	for i := range n.lay {
		L := &n.lay[i]
		w.lay[i] = [12]uint32{at(L.n1w), at(L.n1b), tr(L.inW, 3*d, d, 0, d), at(L.inB), tr(L.outW, d, d, 0, d),
			at(L.outB), at(L.n2w), at(L.n2b), tr(L.l1W, ff, d, 0, d), at(L.l1B), tr(L.l2W, d, ff, 0, ff), at(L.l2B)}
	}
	n.cw = unsafe.Pointer(cn)
}

func webForward(n *GoNet, sc *GoScratch, _, want int, tf []float32, ti []int32, ntok int, gf []float32,
	gi []int32, oi []int32, of []float32, nopt int, deckI []int32, deckN []float32, logits []float32) float32 {
	webYield()
	if RecordRow != nil && deckN != nil {
		RecordRow(Row{NTok: ntok, NOpt: min(nopt, len(logits)), TokF: tf[:ntok*TokNF], TokI: ti[:ntok*TokNI], GloF: gf[:GloNF],
			GloI: gi[:GloNI], OptI: oi[:min(nopt, len(logits))*OptNI], OptF: of[:min(nopt, len(logits))*OptNF], DeckI: deckI, DeckN: deckN})
	}
	cn := (*webNet)(n.cw)
	w := unsafe.Pointer(&cn.w)
	if nopt > len(logits) {
		nopt = len(logits)
	}
	if need := int(kernBufSize(w, int32(ntok), int32(nopt))); cap(sc.cbuf) < need {
		sc.cbuf = make([]float32, need+need/4)
	}
	if cap(sc.crow) < max(ntok, 1) {
		sc.crow = make([]int32, max(ntok, 1)+16)
	}
	deckK := min(len(deckI), len(deckN))
	if n.deck0W == nil {
		deckK = 0
	}
	if traceOn {
		k := min(nopt, len(logits))
		traceAsk(want, tf, ti, ntok, gf, gi, oi, of, k, deckI[:deckK], deckN[:deckK])
	}
	v := kernFwd(w, int32(want), addr(tf), addr(ti), int32(ntok), addr(gf), addr(gi), addr(oi), addr(of), int32(nopt),
		addr(deckI[:deckK]), addr(deckN[:deckK]), int32(deckK), addr(logits), addr(sc.cbuf[:cap(sc.cbuf)]),
		addr(sc.crow[:cap(sc.crow)]))
	if traceOn {
		var one []float32
		var scores []float32
		if want&WantValue != 0 {
			one = []float32{v}
		}
		if want&WantLogits != 0 {
			scores = logits[:min(nopt, len(logits))]
		}
		traceAnswer(one, scores)
	}
	if webCheck {
		var gsc GoScratch
		webWhere = fmt.Sprintf("one at a time, %d tokens, %d options", ntok, nopt)
		g := make([]float32, len(logits))
		gv := n.forwardGo(&gsc, want, tf, ti, ntok, gf, gi, oi, of, nopt, deckI, deckN, g)
		if want&WantValue != 0 {
			webDiff(v, gv)
		}
		if want&WantLogits != 0 {
			for j := 0; j < nopt; j++ {
				webDiff(logits[j], g[j])
			}
		}
	}
	return v
}

var (
	webWrong int
	webWhere string // the call being compared, for the log
	webMax   float64
	webSeen  int
	webShown int
)

func webDiff(a, b float32) {
	if d := math.Abs(float64(a) - float64(b)); d > webMax || d != d {
		webMax = d
	}
	if math.Abs(float64(a)-float64(b))/math.Max(1, math.Abs(float64(b))) > 2e-3 || a != a {
		if webWrong++; webWrong <= 8 {
			fmt.Printf("gonet web check: WRONG %v, plain Go says %v, %s, after %d outputs\n", a, b, webWhere, webSeen)
		}
	}
	if webSeen++; webSeen >= webShown+50000 {
		webShown = webSeen
		fmt.Printf("gonet web check: %d outputs, largest difference from the Go forward %g\n", webSeen, webMax)
	}
}

func webForwardRows(n *GoNet, bs *GoBatchScratch, _ int, src *rowsSrc, rows, want []int32) {
	webYieldNow()
	cn := (*webNet)(n.cw)
	w := unsafe.Pointer(&cn.w)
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
	need := int(kernRowSize(w, int32(Tt), int32(H1), int32(NO), int32(maxT1), int32(len(rows))))
	if cap(bs.cbuf) < need {
		bs.cbuf = make([]float32, need+need/4)
	}
	if ni := 5*len(rows) + Tt + 8; cap(bs.cint) < ni {
		bs.cint = make([]int32, ni+ni/4)
	}
	deckK := src.deckK
	if n.deck0W == nil || len(src.deckI) == 0 {
		deckK = 0
	}
	in := webRows{n: int32(len(rows)), T: int32(src.T), O: int32(src.O), deckK: int32(deckK),
		rows: a32(rows), want: a32(want), tf: a32(src.tf), gf: a32(src.gf), of: a32(src.of), ti: a32(src.ti),
		gi: a32(src.gi), oi: a32(src.oi), ntok: a32(src.ntok), nopt: a32(src.nopt), logits: a32(src.logits),
		value: a32(src.value)}
	if deckK > 0 {
		in.deckI, in.deckN = a32(src.deckI), a32(src.deckN)
	}
	if traceOn {
		for b, r := range rows {
			i, T, O, K := int(r), src.T, src.O, src.deckK
			var di []int32
			var dn []float32
			if deckK > 0 {
				di, dn = src.deckI[i*K:(i+1)*K], src.deckN[i*K:(i+1)*K]
			}
			traceAsk(int(want[b]), src.tf[i*T*TokNF:], src.ti[i*T*TokNI:], int(src.ntok[i]), src.gf[i*GloNF:], src.gi[i*GloNI:],
				src.oi[i*O*OptNI:], src.of[i*O*OptNF:], max(min(int(src.nopt[i]), O), 0), di, dn)
		}
	}
	kernFwdRows(w, unsafe.Pointer(&in), addr(bs.cbuf[:cap(bs.cbuf)]), addr(bs.cint[:cap(bs.cint)]))
	if traceOn {
		for b, r := range rows {
			i, O := int(r), src.O
			var one, scores []float32
			if int(want[b])&WantValue != 0 {
				one = src.value[i : i+1]
			}
			if int(want[b])&WantLogits != 0 {
				scores = src.logits[i*O : i*O+max(min(int(src.nopt[i]), O), 0)]
			}
			traceAnswer(one, scores)
		}
	}
	if webCheck {
		var gsc GoScratch
		for b, r := range rows {
			i, T, O, K := int(r), src.T, src.O, src.deckK
			var di []int32
			var dn []float32
			if K > 0 && len(src.deckI) > 0 {
				di, dn = src.deckI[i*K:(i+1)*K], src.deckN[i*K:(i+1)*K]
			}
			webWhere = fmt.Sprintf("batch of %d, row %d, %d tokens, %d options", len(rows), b, src.ntok[i], src.nopt[i])
			g := make([]float32, O)
			gv := n.forwardGo(&gsc, int(want[b]), src.tf[i*T*TokNF:(i+1)*T*TokNF], src.ti[i*T*TokNI:(i+1)*T*TokNI],
				int(src.ntok[i]), src.gf[i*GloNF:(i+1)*GloNF], src.gi[i*GloNI:(i+1)*GloNI], src.oi[i*O*OptNI:(i+1)*O*OptNI],
				src.of[i*O*OptNF:(i+1)*O*OptNF], int(src.nopt[i]), di, dn, g)
			if int(want[b])&WantValue != 0 {
				webDiff(src.value[i], gv)
			}
			if int(want[b])&WantLogits != 0 {
				for j := 0; j < min(int(src.nopt[i]), O); j++ {
					webDiff(src.logits[i*O+j], g[j])
				}
			}
		}
	}
}

// CheckSummary says what comparing every answer found (ORGANIC_WASM_CHECK=1), or "" when it is off.
func CheckSummary() string {
	if !webCheck {
		return ""
	}
	return fmt.Sprintf("every answer compared: %d outputs, %d wrong, largest difference %g", webSeen, webWrong, webMax)
}
