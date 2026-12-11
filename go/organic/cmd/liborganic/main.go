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
	"sync"
	"unsafe"

	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/jmmL/myr/go/organic"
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
	delete(envs, int64(h))
	mu.Unlock()
}

type spec struct {
	Config organic.Config `json:"config"`
	Dims   map[string]int `json:"dims"`
	Vocab  map[string]int `json:"vocab"`
	Names  []string       `json:"names"`
	Ops    map[string]int `json:"ops"`   // program-step codes the behaviour checks read (ids as in ins_i, i.e. op+1)
	AllOps map[string]int `json:"all_ops"` // every named op, as op+1 (scoring and measurement only, exp 056)
	Trigs  map[string]int `json:"trigs"` // trigger event codes as in ab_i[...,1] (event+1)
	Kinds  map[string]int `json:"kinds"` // ability kinds as in ab_i[...,0] (kind+1)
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
			"tok_nf": organic.TokNF, "tok_ni": organic.TokNI, "glo_nf": organic.GloNF, "glo_ni": organic.GloNI,
			"opt_ni": organic.OptNI, "opt_nf": organic.OptNF},
		Vocab: map[string]int{"ab_kind": organic.VocabAbKind, "trig": organic.VocabTrig, "static": organic.VocabStatic,
			"repl": organic.VocabRepl, "tgt_kind": organic.VocabTgtKind, "ctrl": organic.VocabCtrl, "whose": organic.VocabWhose,
			"op": organic.VocabOp, "ref": organic.VocabRef, "vkind": organic.VocabVKind, "zone": organic.VocabZone,
			"stack_kind": organic.VocabStackK, "decision": organic.VocabDecision, "choice": organic.VocabChoice,
			"step": organic.VocabStep, "action": organic.VocabAction, "mode": organic.VocabMode}}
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
	ct := e.Cards
	copy(f32(cardF, len(ct.CardF)), ct.CardF)
	copy(i32(abI, len(ct.AbI)), ct.AbI)
	copy(f32(abF, len(ct.AbF)), ct.AbF)
	copy(i32(insI, len(ct.InsI)), ct.InsI)
	copy(f32(insF, len(ct.InsF)), ct.InsF)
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

func main() {}
