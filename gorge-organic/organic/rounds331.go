//go:build cgo

package organic

/*
#include <stdint.h>
#include <string.h>
#if defined(__x86_64__) && defined(__F16C__)
#include <immintrin.h>
#endif

// float32 -> float16 to nearest, ties to even: what numpy's astype(np.float16) does for every value that is not NaN.
static void half331(const float* s, uint16_t* d, size_t n) {
	size_t i = 0;
#if defined(__x86_64__) && defined(__F16C__)
	for (; i + 8 <= n; i += 8)
		_mm_storeu_si128((__m128i*)(d + i), _mm256_cvtps_ph(_mm256_loadu_ps(s + i), _MM_FROUND_TO_NEAREST_INT));
	for (; i < n; i++) d[i] = _cvtss_sh(s[i], _MM_FROUND_TO_NEAREST_INT);
#else
	for (; i < n; i++) {
		_Float16 h = (_Float16)s[i];
		memcpy(d + i, &h, 2);
	}
#endif
}

static void short331(const int32_t* s, int16_t* d, size_t n) {
	for (size_t i = 0; i < n; i++) d[i] = (int16_t)s[i];
}

// A row's seven arrays in one call: entering and leaving C costs more than most of them.
static void row331(const float* tf, uint16_t* tfd, size_t ntf, const float* of, uint16_t* ofd, size_t nof,
		const float* tg, uint16_t* tgd, size_t ntg, const int32_t* ti, int16_t* tid, size_t nti,
		const int32_t* oi, int16_t* oid, size_t noi, const int32_t* gi, int16_t* gid, size_t ngi,
		const int32_t* di, int16_t* did, size_t ndi) {
	half331(tf, tfd, ntf);
	half331(of, ofd, nof);
	half331(tg, tgd, ntg);
	short331(ti, tid, nti);
	short331(oi, oid, noi);
	short331(gi, gid, ngi);
	short331(di, did, ndi);
}
*/
import "C"

import (
	"errors"
	"runtime"
	"slices"
	"unsafe"
)

// Experiment 331: several lockstep rounds in one call (StepRounds), for raw recorded self-play whose every move a Go
// network answers.
//
// Under SearchStep every slot stops after each decision: the slots wait for the slowest one, then for the caller to copy
// the round's rows, one round at a time (on a Colab L4 that left about a quarter of the engine's threads idle). Here a
// slot copies its own row (packed as the trainer stores it) on its own thread and plays on, k decisions in a row; the
// caller gets the k rounds' rows and game ends at once, in the order k SearchStep calls would have handed them out. A
// slot's games depend only on its own random stream, so the games and rows are the same. What differs: a network the
// caller swaps in between calls takes effect at a k-round boundary, and game ids (already given out in the order the
// slots happen to start games) can differ, as they do between any two runs.

// slotLog is what one slot recorded in the current StepRounds call.
type slotLog struct {
	rows       []rowMeta
	ends       []endMeta
	tokF, optF []uint16 // half floats
	tgt        []uint16
	tokI, optI []int16
	gloF       []float32
	gloI       []int16
	deckI      []int16
	deckN      []int8
}

type rowMeta struct {
	round            int32
	ntok, nopt, act  int16
	seat, rec        int8
	game             int64
	logp, val, rootQ float32
}

type endMeta struct {
	round, winner, code, turns int32
	game                       int64
}

func (l *slotLog) reset() {
	l.rows, l.ends = l.rows[:0], l.ends[:0]
	l.tokF, l.optF, l.tgt = l.tokF[:0], l.optF[:0], l.tgt[:0]
	l.tokI, l.optI = l.tokI[:0], l.optI[:0]
	l.gloF, l.gloI, l.deckI, l.deckN = l.gloF[:0], l.gloI[:0], l.deckI[:0], l.deckN[:0]
}

// addHalf and addShort pack one array: logPark's arrays go through row331 together, the tests' one at a time.
func addHalf(dst []uint16, src []float32) []uint16 {
	n := len(dst)
	dst = slices.Grow(dst, len(src))[:n+len(src)]
	if len(src) > 0 {
		C.half331((*C.float)(unsafe.Pointer(&src[0])), (*C.uint16_t)(unsafe.Pointer(&dst[n])), C.size_t(len(src)))
	}
	return dst
}

func addShort(dst []int16, src []int32) []int16 {
	n := len(dst)
	dst = slices.Grow(dst, len(src))[:n+len(src)]
	if len(src) > 0 {
		C.short331((*C.int32_t)(unsafe.Pointer(&src[0])), (*C.int16_t)(unsafe.Pointer(&dst[n])), C.size_t(len(src)))
	}
	return dst
}

// more makes room for src's elements at the end of dst: the longer slice, and where the new part starts.
func more[D, S any](dst []D, src []S) ([]D, *D) {
	n := len(dst)
	dst = slices.Grow(dst, len(src)+1)[:n+len(src)]
	return dst, unsafe.SliceData(dst[n:])
}

// The C types of row331's arguments.
func cf(s []float32) *C.float  { return (*C.float)(unsafe.SliceData(s)) }
func ci(s []int32) *C.int32_t  { return (*C.int32_t)(unsafe.SliceData(s)) }
func cu(d *uint16) *C.uint16_t { return (*C.uint16_t)(d) }
func cs(d *int16) *C.int16_t   { return (*C.int16_t)(d) }
func cn(n int) C.size_t        { return C.size_t(n) }

// logPark is park inside StepRounds: it logs what row i holds and reports whether the slot plays on.
func (sl *slot) logPark() bool {
	e, i := sl.e, sl.row
	b, sb := e.b, e.sb
	round := sl.rounds - sl.left
	l := &sl.log
	if sb.Record[i] > 0 {
		T, O := e.cfg.Tokens, e.cfg.Options
		nt, no := int(b.NTok[i]), int(b.NOpt[i])
		l.rows = append(l.rows, rowMeta{round: int32(round), ntok: int16(nt), nopt: int16(no), act: int16(sb.Act[i]),
			seat: int8(b.Seat[i]), rec: int8(sb.Record[i]), game: b.Game[i], logp: sb.LogP[i], val: sb.Val[i], rootQ: sb.RootQ[i]})
		tf, of, tg := b.TokF[i*T*TokNF:(i*T+nt)*TokNF], b.OptF[i*O*OptNF:(i*O+no)*OptNF], sb.Target[i*O:i*O+no]
		ti, oi, gi, di := b.TokI[i*T*TokNI:(i*T+nt)*TokNI], b.OptI[i*O*OptNI:(i*O+no)*OptNI], b.GloI[i*GloNI:(i+1)*GloNI], b.DeckI[i*DeckK:(i+1)*DeckK]
		var tfd, ofd, tgd *uint16
		var tid, oid, gid, did *int16
		l.tokF, tfd = more(l.tokF, tf)
		l.optF, ofd = more(l.optF, of)
		l.tgt, tgd = more(l.tgt, tg)
		l.tokI, tid = more(l.tokI, ti)
		l.optI, oid = more(l.optI, oi)
		l.gloI, gid = more(l.gloI, gi)
		l.deckI, did = more(l.deckI, di)
		C.row331(cf(tf), cu(tfd), cn(len(tf)), cf(of), cu(ofd), cn(len(of)), cf(tg), cu(tgd), cn(len(tg)),
			ci(ti), cs(tid), cn(len(ti)), ci(oi), cs(oid), cn(len(oi)), ci(gi), cs(gid), cn(len(gi)), ci(di), cs(did), cn(len(di)))
		l.gloF = append(l.gloF, b.GloF[i*GloNF:(i+1)*GloNF]...)
		for _, v := range b.DeckN[i*DeckK : (i+1)*DeckK] {
			l.deckN = append(l.deckN, int8(v))
		}
	}
	if b.EndGame[i] >= 0 {
		l.ends = append(l.ends, endMeta{round: int32(round), winner: b.EndWinner[i], code: b.EndCode[i], turns: b.EndTurns[i], game: b.EndGame[i]})
		b.EndGame[i], b.EndCode[i], b.EndWinner[i], b.EndSeat[i], b.EndDeal[i], b.EndTurns[i] = -1, 0, -1, -1, -1, 0
	}
	sl.left--
	if sl.left == 0 {
		return false
	}
	runtime.Gosched() // to the back of the queue: the slots stay about level, so none is left to run alone at the end
	return true
}

var errRounds = errors.New("organic: StepRounds needs raw recorded self-play (Record, BindRecordAct, a Go network for every model; no play-outs, tree search, look, peek or per-option records)")

// roundsOK reports whether every move of this Env can be played without the caller.
func (e *Env) roundsOK() bool {
	c := &e.cfg
	if e.b == nil || e.sb == nil || !c.Record || e.sb.Record == nil || e.sb.Act == nil || c.Opp != OppSelf || c.OppAsync ||
		c.PlayoutAsync || c.Playout > 0 || c.OppPlayout > 0 || c.RootPar > 1 || c.Sims > 0 || c.OppModelSims > 0 || e.rows > 0 || e.pk != nil || e.sb.LogPi != nil || e.lookTau(0) > 0 || e.lookTau(1) > 0 ||
		e.fork268 != nil || e.hist277 != nil {
		return false
	}
	models := 1
	if c.SplitSeats {
		models = 2
	}
	for m := range models {
		if m >= len(e.gonets) || e.gonets[m] == nil {
			return false
		}
	}
	return true
}

// StepRounds is k SearchStep calls in one. It returns how many rows, tokens, options and game ends TakeRounds will copy.
func (e *Env) StepRounds(k int) (rows, toks, opts, ends int, err error) {
	if k < 1 || !e.roundsOK() {
		return 0, 0, 0, 0, errRounds
	}
	e.clearEnds()
	n := 0
	for _, sl := range e.slots {
		sl.log.reset()
		if !sl.done {
			sl.rounds, sl.left = k, k
			n++
		}
	}
	e.wg.Add(n)
	for _, sl := range e.slots {
		if sl.left > 0 {
			sl.resume <- struct{}{}
		}
	}
	e.wg.Wait()
	for _, sl := range e.slots {
		sl.left = 0 // a slot whose deals ran out stopped early
		rows += len(sl.log.rows)
		ends += len(sl.log.ends)
		toks += len(sl.log.tokI) / TokNI
		opts += len(sl.log.tgt)
	}
	return rows, toks, opts, ends, e.panicStop()
}

// RoundRows are TakeRounds' arrays, sized by StepRounds' counts. Types are the trainer's (train_a4.Collector._harvest).
type RoundRows struct {
	TokF, OptF, Tgt              []uint16
	TokI, OptI, GloI, DeckI      []int16
	NTok, NOpt, Act              []int16
	DeckN, Seat, Rec             []int8
	GloF, LogP, Val, RootQ       []float32
	Game                         []int64
	EndGame                      []int64
	EndWinner, EndCode, EndTurns []int32
}

// TakeRounds copies the last StepRounds call's rows and game ends: by round, then by slot.
func (e *Env) TakeRounds(o *RoundRows) {
	type cur struct{ row, tok, opt, end int }
	at := make([]cur, len(e.slots))
	k := 0
	for _, sl := range e.slots {
		k = max(k, sl.rounds)
	}
	r, t, p, x := 0, 0, 0, 0
	for round := range int32(k) {
		for s, sl := range e.slots {
			l, c := &sl.log, &at[s]
			if c.row < len(l.rows) && l.rows[c.row].round == round {
				m, j := &l.rows[c.row], c.row
				nt, no := int(m.ntok), int(m.nopt)
				copy(o.TokF[t*TokNF:], l.tokF[c.tok*TokNF:(c.tok+nt)*TokNF])
				copy(o.TokI[t*TokNI:], l.tokI[c.tok*TokNI:(c.tok+nt)*TokNI])
				copy(o.OptI[p*OptNI:], l.optI[c.opt*OptNI:(c.opt+no)*OptNI])
				copy(o.OptF[p*OptNF:], l.optF[c.opt*OptNF:(c.opt+no)*OptNF])
				copy(o.Tgt[p:], l.tgt[c.opt:c.opt+no])
				copy(o.GloF[r*GloNF:], l.gloF[j*GloNF:(j+1)*GloNF])
				copy(o.GloI[r*GloNI:], l.gloI[j*GloNI:(j+1)*GloNI])
				copy(o.DeckI[r*DeckK:], l.deckI[j*DeckK:(j+1)*DeckK])
				copy(o.DeckN[r*DeckK:], l.deckN[j*DeckK:(j+1)*DeckK])
				o.NTok[r], o.NOpt[r], o.Act[r], o.Seat[r], o.Rec[r], o.Game[r] = m.ntok, m.nopt, m.act, m.seat, m.rec, m.game
				o.LogP[r], o.Val[r], o.RootQ[r] = m.logp, m.val, m.rootQ
				c.row, c.tok, c.opt = c.row+1, c.tok+nt, c.opt+no
				r, t, p = r+1, t+nt, p+no
			}
			if c.end < len(l.ends) && l.ends[c.end].round == round {
				d := &l.ends[c.end]
				o.EndGame[x], o.EndWinner[x], o.EndCode[x], o.EndTurns[x] = d.game, d.winner, d.code, d.turns
				c.end++
				x++
			}
		}
	}
}
