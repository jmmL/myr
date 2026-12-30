// liborganic exposes organic.Env to Python (ctypes) as a C shared library.
//
//	go build -buildmode=c-shared -o liborganic.dylib ./organic/cmd/liborganic
package main

/*
#include <stdint.h>
#include <stdlib.h>
*/
import "C"

import (
	"encoding/json"
	"fmt"
	"os"
	"runtime"
	"runtime/debug"
	"runtime/pprof"
	"sync"
	"time"
	"unsafe"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/organic"
)

var (
	mu      sync.Mutex
	envs          = map[int64]*organic.Env{}
	nextH   int64 = 1
	lastErr string
)

func get(h C.int64_t) *organic.Env {
	mu.Lock()
	defer mu.Unlock()
	return envs[int64(h)]
}

func fail(err error) C.int {
	mu.Lock()
	lastErr = err.Error()
	mu.Unlock()
	return -1
}

//export org_last_error
func org_last_error() *C.char {
	mu.Lock()
	defer mu.Unlock()
	return C.CString(lastErr)
}

// buildCommit may be set at link time (-ldflags "-X main.buildCommit=<sha>") when the build has no git metadata.
var buildCommit string

//export org_build_info
func org_build_info() *C.char {
	// Exp 196: which gorge-organic commit this library was built from, so every result row can say what produced it.
	out := map[string]any{"revision": buildCommit, "modified": false, "go": runtime.Version()}
	if bi, ok := debug.ReadBuildInfo(); ok {
		for _, s := range bi.Settings {
			switch s.Key {
			case "vcs.revision":
				if buildCommit == "" {
					out["revision"] = s.Value
				}
			case "vcs.modified":
				out["modified"] = s.Value == "true"
			case "vcs.time":
				out["time"] = s.Value
			}
		}
	}
	b, _ := json.Marshal(out)
	return C.CString(string(b))
}

//export org_free_string
func org_free_string(s *C.char) { C.free(unsafe.Pointer(s)) }

//export org_new
func org_new(cfgJSON *C.char) C.int64_t {
	var cfg organic.Config
	if err := json.Unmarshal([]byte(C.GoString(cfgJSON)), &cfg); err != nil {
		fail(err)
		return 0
	}
	e, err := organic.New(cfg)
	if err != nil {
		fail(err)
		return 0
	}
	mu.Lock()
	h := nextH
	nextH++
	envs[h] = e
	mu.Unlock()
	return C.int64_t(h)
}

//export org_free
func org_free(h C.int64_t) {
	mu.Lock()
	e := envs[int64(h)]
	delete(envs, int64(h))
	mu.Unlock()
	if e != nil {
		e.Close() // release its tables from dirac's registry (before 2026-12-15 they outlived the Env)
	}
	if p := os.Getenv("ORGANIC_HEAPPROF"); p != "" { // diagnostics: the live heap after every free
		runtime.GC()
		heapN++
		if f, err := os.Create(fmt.Sprintf("%s.%03d", p, heapN)); err == nil {
			pprof.WriteHeapProfile(f)
			f.Close()
		}
	}
}

var heapN int

// ORGANIC_MEMLOG (diagnostics): every 30 s, append the Go heap in use, the heap held from the OS and the live tables.
func init() {
	p := os.Getenv("ORGANIC_MEMLOG")
	if p == "" {
		return
	}
	go func() {
		for t0 := time.Now(); ; time.Sleep(30 * time.Second) {
			var m runtime.MemStats
			runtime.ReadMemStats(&m)
			mu.Lock()
			n := len(envs)
			mu.Unlock()
			if f, err := os.OpenFile(p, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644); err == nil {
				fmt.Fprintf(f, "%.0f s heap_alloc_mb %.0f heap_sys_mb %.0f released_mb %.0f stack_mb %.0f sys_mb %.0f envs %d tables %d\n",
					time.Since(t0).Seconds(), float64(m.HeapAlloc)/(1<<20), float64(m.HeapSys)/(1<<20),
					float64(m.HeapReleased)/(1<<20), float64(m.StackSys)/(1<<20), float64(m.Sys)/(1<<20), n, dirac.RegisteredTables())
				f.Close()
			}
			if f, err := os.Create(p + ".prof"); err == nil {
				pprof.WriteHeapProfile(f)
				f.Close()
			}
		}
	}()
}

// org_heap_mb returns the Go heap in use (MB) after a GC, and the heap the runtime holds from the OS (diagnostics).
//
//export org_heap_mb
func org_heap_mb(inuse, sys *C.double) {
	runtime.GC()
	var m runtime.MemStats
	runtime.ReadMemStats(&m)
	*inuse = C.double(float64(m.HeapAlloc) / (1 << 20))
	*sys = C.double(float64(m.HeapSys-m.HeapReleased) / (1 << 20))
}

type spec struct {
	Config organic.Config `json:"config"`
	Dims   map[string]int `json:"dims"`
	Vocab  map[string]int `json:"vocab"`
	Names  []string       `json:"names"`
	Ops    map[string]int `json:"ops"`     // program-step codes the behaviour checks read (ids as in ins_i, i.e. op+1)
	AllOps map[string]int `json:"all_ops"` // every named op, as op+1 (scoring and measurement only, exp 056)
	Trigs  map[string]int `json:"trigs"`   // trigger event codes as in ab_i[...,1] (event+1)
	Kinds  map[string]int `json:"kinds"`   // ability kinds as in ab_i[...,0] (kind+1)
	Exts   map[string]int `json:"exts"`    // exp 347: extension effects as in ins_code[...,0]
}

//export org_spec
func org_spec(h C.int64_t) *C.char {
	e := get(h)
	if e == nil {
		return nil
	}
	sp := spec{Config: e.Config(), Names: e.Cards.Names,
		Dims: map[string]int{"cards": e.Cards.N, "card_nf": organic.CardNF, "max_ab": organic.MaxAb, "ab_ni": organic.AbNI,
			"ab_nf": organic.AbNF, "max_ins": organic.MaxIns, "ins_ni": organic.InsNI, "ins_nf": organic.InsNF,
			"tok_nf": organic.TokNF, "tok_ni": organic.TokNI, "glo_nf": organic.GloNF, "deck_k": organic.DeckK, "glo_ni": organic.GloNI,
			"opt_ni": organic.OptNI, "opt_nf": organic.OptNF,
			"card_xni": organic.CardXNI, "fslots": organic.FSlots, "fx_ni": organic.FXNI, "fx_nf": organic.FXNF, "plctr": 1,
			"ab_code_ni": organic.AbCodeNI, "ins_code_ni": organic.InsCodeNI, "tgt_code_ni": organic.TgtCodeNI,
			"inputs": max(e.Config().Inputs, 1), "opp_inputs": max(e.Config().OppInputs, 1)},
		Vocab: map[string]int{"ab_kind": organic.VocabAbKind, "trig": organic.VocabTrig, "static": organic.VocabStatic,
			"repl": organic.VocabRepl, "tgt_kind": organic.VocabTgtKind, "ctrl": organic.VocabCtrl, "whose": organic.VocabWhose,
			"op": organic.VocabOp, "ref": organic.VocabRef, "vkind": organic.VocabVKind, "zone": organic.VocabZone,
			"stack_kind": organic.VocabStackK, "decision": organic.VocabDecision, "choice": organic.VocabChoice,
			"step": organic.VocabStep, "action": organic.VocabAction, "mode": organic.VocabMode,
			"sub": organic.VocabSub, "pred": organic.VocabPred, "owner": organic.VocabOwner, "word": organic.VocabWord,
			"ext": organic.VocabExt, "code": organic.VocabCode}, Exts: organic.ExtNames()}
	sp.Ops = map[string]int{}
	for _, o := range []kop.Op{kop.OpDealDamage, kop.OpDealDamageEx, kop.OpDealDamageDivided, kop.OpDealDamageFrom,
		kop.OpDestroy, kop.OpExile, kop.OpBounce, kop.OpFight} {
		sp.Ops[o.String()] = int(o) + 1
	}
	sp.AllOps = map[string]int{}
	for o := 0; o < organic.VocabOp-1 && o < 256; o++ {
		if n := kop.Op(o).String(); n != "Op(?)" {
			sp.AllOps[n] = o + 1
		}
	}
	sp.Trigs = map[string]int{"ETB": int(kop.TrigETB) + 1}
	sp.Kinds = map[string]int{"Spell": int(kop.AbSpell) + 1, "Activated": int(kop.AbActivated) + 1,
		"Triggered": int(kop.AbTriggered) + 1, "Static": int(kop.AbStatic) + 1}
	raw, _ := json.Marshal(sp)
	return C.CString(string(raw))
}

func f32(p unsafe.Pointer, n int) []float32 { return unsafe.Slice((*float32)(p), n) }
func i32(p unsafe.Pointer, n int) []int32   { return unsafe.Slice((*int32)(p), n) }
func i64(p unsafe.Pointer, n int) []int64   { return unsafe.Slice((*int64)(p), n) }

//export org_cards
func org_cards(h C.int64_t, cardF, abI, abF, insI, insF unsafe.Pointer) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	ct, _, _, err := e.CardRows()
	if err != nil {
		return -1
	}
	copy(f32(cardF, len(ct.CardF)), ct.CardF)
	copy(i32(abI, len(ct.AbI)), ct.AbI)
	copy(f32(abF, len(ct.AbF)), ct.AbF)
	copy(i32(insI, len(ct.InsI)), ct.InsI)
	copy(f32(insF, len(ct.InsF)), ct.InsF)
	return 0
}

// org_cards_x copies the exp 227 card rows (cardsx.go): card_xi [N*CardXNI], fx_i, fx_f [N*MaxAb*FSlots*FXNI|FXNF].
//
//export org_cards_x
func org_cards_x(h C.int64_t, cardXI, fxI, fxF unsafe.Pointer) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	_, cx, _, err := e.CardRows()
	if err != nil {
		return -1
	}
	copy(i32(cardXI, len(cx.CardXI)), cx.CardXI)
	copy(i32(fxI, len(cx.FXI)), cx.FXI)
	copy(f32(fxF, len(cx.FXF)), cx.FXF)
	return 0
}

// org_card_codes copies the exp 347 rows (cardcodes.go): ab_code [N*MaxAb*AbCodeNI], ins_code
// [N*MaxAb*MaxIns*InsCodeNI], tgt_code [N*MaxAb*TgtCodeNI].
//
//export org_card_codes
func org_card_codes(h C.int64_t, ab, ins, tgt unsafe.Pointer) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	_, _, cc, err := e.CardRows()
	if err != nil {
		return -1
	}
	copy(i32(ab, len(cc.Ab)), cc.Ab)
	copy(i32(ins, len(cc.Ins)), cc.Ins)
	copy(i32(tgt, len(cc.Tgt)), cc.Tgt)
	return 0
}

// org_bind takes 18 buffer pointers in organic.Buffers field order.
//
//export org_bind
func org_bind(h C.int64_t, ptrs *unsafe.Pointer, n C.int) C.int {
	e := get(h)
	if e == nil || n != 18 {
		return -1
	}
	p := unsafe.Slice(ptrs, 18)
	c := e.Config()
	B, T, O := c.Batch, c.Tokens, c.Options
	b := &organic.Buffers{
		TokF: f32(p[0], B*T*organic.TokNF), TokI: i32(p[1], B*T*organic.TokNI), NTok: i32(p[2], B),
		GloF: f32(p[3], B*organic.GloNF), GloI: i32(p[4], B*organic.GloNI),
		OptI: i32(p[5], B*O*organic.OptNI), OptF: f32(p[6], B*O*organic.OptNF), NOpt: i32(p[7], B),
		Seat: i32(p[8], B), Game: i64(p[9], B), Active: i32(p[10], B),
		EndGame: i64(p[11], B), EndCode: i32(p[12], B), EndWinner: i32(p[13], B), EndSeat: i32(p[14], B),
		EndDeal: i32(p[15], B), EndTurns: i32(p[16], B), Deal: i32(p[17], B),
	}
	if err := e.Bind(b); err != nil {
		return fail(err)
	}
	return 0
}

//export org_bind_search
func org_bind_search(h C.int64_t, model, logits, value unsafe.Pointer) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	c := e.Config()
	sb := &organic.SearchBuffers{Model: i32(model, c.Batch), Logits: f32(logits, c.Batch*c.Options), Value: f32(value, c.Batch)}
	if err := e.BindSearch(sb); err != nil {
		return fail(err)
	}
	return 0
}

//export org_bind_record
func org_bind_record(h C.int64_t, record, target, rootQ unsafe.Pointer) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	c := e.Config()
	if err := e.BindRecord(i32(record, c.Batch), f32(target, c.Batch*c.Options), f32(rootQ, c.Batch)); err != nil {
		return fail(err)
	}
	return 0
}

//export org_bind_record_act
func org_bind_record_act(h C.int64_t, act, logp, val unsafe.Pointer) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	B := e.Config().Batch
	if err := e.BindRecordAct(i32(act, B), f32(logp, B), f32(val, B)); err != nil {
		return fail(err)
	}
	return 0
}

//export org_bind_record_q
func org_bind_record_q(h C.int64_t, logPi, candQ, candN unsafe.Pointer) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	c := e.Config()
	n := c.Batch * c.Options
	if err := e.BindRecordQ(f32(logPi, n), f32(candQ, n), i32(candN, n)); err != nil {
		return fail(err)
	}
	return 0
}

//export org_bind_peek
func org_bind_peek(h C.int64_t, oppDeck, oppHand, oppSeen unsafe.Pointer) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	B := e.Config().Batch
	pk := &organic.PeekBuffers{OppDeck: i32(oppDeck, B), OppHand: i32(oppHand, B*organic.PeekHand), OppSeen: i32(oppSeen, B*organic.PeekSeen)}
	if err := e.BindPeek(pk); err != nil {
		return fail(err)
	}
	return 0
}

//export org_bind_deck
func org_bind_deck(h C.int64_t, deckI, deckN unsafe.Pointer) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	n := e.Config().Batch * organic.DeckK
	if err := e.BindDeck(i32(deckI, n), f32(deckN, n)); err != nil {
		return fail(err)
	}
	return 0
}

//export org_pool_colours
func org_pool_colours(h C.int64_t, out unsafe.Pointer, n C.int) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	if err := e.PoolColours(i32(out, int(n))); err != nil {
		return fail(err)
	}
	return 0
}

//export org_search_flush
func org_search_flush(h C.int64_t) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	e.SearchFlush()
	return 0
}

//export org_set_go_net
func org_set_go_net(h C.int64_t, m C.int, path *C.char) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	if err := e.SetGoNet(int(m), C.GoString(path)); err != nil {
		return fail(err)
	}
	return 0
}

//export org_search_reset
func org_search_reset(h C.int64_t) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	if err := e.SearchReset(); err != nil {
		return fail(err)
	}
	return 0
}

//export org_search_step
func org_search_step(h C.int64_t) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	if err := e.SearchStep(); err != nil {
		return fail(err)
	}
	return 0
}

// org_step_rounds: exp 331, k search steps in one (organic.StepRounds). counts: rows, tokens, options, game ends.
//
//export org_step_rounds
func org_step_rounds(h C.int64_t, k C.int, counts *C.int64_t) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	rows, toks, opts, ends, err := e.StepRounds(int(k))
	if err != nil {
		return fail(err)
	}
	c := unsafe.Slice(counts, 4)
	c[0], c[1], c[2], c[3] = C.int64_t(rows), C.int64_t(toks), C.int64_t(opts), C.int64_t(ends)
	return 0
}

// org_take_rounds copies those rows into the caller's arrays, sized by counts, in the order of env.py ROUND_KEYS.
//
//export org_take_rounds
func org_take_rounds(h C.int64_t, counts *C.int64_t, ptrs *unsafe.Pointer) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	c, p := unsafe.Slice(counts, 4), unsafe.Slice(ptrs, 20)
	r, t, o, x := int(c[0]), int(c[1]), int(c[2]), int(c[3])
	e.TakeRounds(&organic.RoundRows{
		TokF: unsafe.Slice((*uint16)(p[0]), t*organic.TokNF), TokI: unsafe.Slice((*int16)(p[1]), t*organic.TokNI),
		OptI: unsafe.Slice((*int16)(p[2]), o*organic.OptNI), OptF: unsafe.Slice((*uint16)(p[3]), o*organic.OptNF),
		Tgt: unsafe.Slice((*uint16)(p[4]), o), GloF: unsafe.Slice((*float32)(p[5]), r*organic.GloNF),
		GloI: unsafe.Slice((*int16)(p[6]), r*organic.GloNI), Game: unsafe.Slice((*int64)(p[7]), r),
		Seat: unsafe.Slice((*int8)(p[8]), r), NTok: unsafe.Slice((*int16)(p[9]), r), NOpt: unsafe.Slice((*int16)(p[10]), r),
		Act: unsafe.Slice((*int16)(p[11]), r), LogP: unsafe.Slice((*float32)(p[12]), r), Val: unsafe.Slice((*float32)(p[13]), r),
		Rec: unsafe.Slice((*int8)(p[14]), r), RootQ: unsafe.Slice((*float32)(p[15]), r),
		DeckI: unsafe.Slice((*int16)(p[16]), r*organic.DeckK), DeckN: unsafe.Slice((*int8)(p[17]), r*organic.DeckK),
		EndGame: unsafe.Slice((*int64)(p[18]), x), EndWinner: unsafe.Slice((*int32)(p[19]), 3*x)[:x],
		EndCode: unsafe.Slice((*int32)(p[19]), 3*x)[x : 2*x], EndTurns: unsafe.Slice((*int32)(p[19]), 3*x)[2*x:],
	})
	return 0
}

//export org_reset
func org_reset(h C.int64_t) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	if err := e.Reset(); err != nil {
		return fail(err)
	}
	return 0
}

//export org_step
func org_step(h C.int64_t, actions unsafe.Pointer) C.int {
	e := get(h)
	if e == nil {
		return -1
	}
	if err := e.Step(i32(actions, e.Config().Batch)); err != nil {
		return fail(err)
	}
	return 0
}

//export org_stats
func org_stats(h C.int64_t) *C.char {
	e := get(h)
	if e == nil {
		return nil
	}
	raw, _ := json.Marshal(e.Stats())
	return C.CString(string(raw))
}

// org_open_log returns, as JSON, the logged openings of games ended since the last call (exp 090, Config.OpenLog).
//
//export org_open_log
func org_open_log(h C.int64_t) *C.char {
	e := get(h)
	if e == nil {
		return nil
	}
	raw, _ := json.Marshal(e.OpenLog())
	return C.CString(string(raw))
}

func main() {}
