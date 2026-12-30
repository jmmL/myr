package organic

// Core ML bridge (exp 159): play-out rows answered by a Core ML server (organic/coreml_serve.py, Neural Engine) next
// to the Go network on the CPU, so the two add up instead of the coprocessor replacing the CPU.
//
// A play-out round with Config.CoreMLSock set and a Core ML name for the seat's model (Config.CoreMLModels) steps
// its rows in lockstep, like the caller-answers path: the workers encode their rows' next positions, then the slot
// either sends all of them to the server in one request (when this process has fewer than Config.CoreMLInflight rows
// waiting on the server) or answers them in Go as usual. Rows the server's fixed shapes can't take (more than 64
// tokens or 32 options) are always answered in Go. So the server gets as much as it can take and the CPU the rest.
// Answers are the same model's (fp16 on the Neural Engine: 99.94% same top move on 102,393 held-out positions,
// exp 157); everything else (deals, random streams, the stop rule) is unchanged, and nothing here sees more than
// the encoded, redacted rows the Go network sees.
//
// Wire format (little-endian), one connection per Env, requests multiplexed by id:
//
//	request:  u32 'CML1', u32 id, u8 name length, name, u32 n32, u32 n64,
//	          then for each bucket T (32 rows first, then 64): tok_f [n,T,64]f32, tok_i [n,T,8]i32, ntok [n]i32,
//	          glo_f [n,24]f32, glo_i [n,8]i32, opt_i [n,32,6]i32, opt_f [n,32,4]f32, nopt [n]i32 (padding zeros)
//	response: u32 id, u32 n (n32+n64, or 0xFFFFFFFF and an error string), value [n]f32, logits [n,32]f32

import (
	"bufio"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"math"
	"net"
	"os"
	"sync"
	"sync/atomic"
	"time"
)

const (
	cmlMagic   = 0x314C4D43 // "CML1"
	cmlO       = 32
	cmlTSmall  = 32
	cmlTLarge  = 64
	cmlDefault = 384 // rows in flight per process (Config.CoreMLInflight 0)
)

type cmlReply struct {
	vals   []float32
	logits []float32
	err    error
}

type cmlClient struct {
	sock     string
	inflight int64 // admission limit, rows
	busy     atomic.Int64
	wmu      sync.Mutex
	conn     net.Conn
	w        *bufio.Writer
	pmu      sync.Mutex
	pending  map[uint32]chan cmlReply
	nextID   atomic.Uint32
	dead     atomic.Bool
	// counters (logged to stderr every minute while in use)
	rows, local, reqs, refused atomic.Int64
	waitNs                     atomic.Int64
	lastLog                    atomic.Int64
}

func newCMLClient(sock string, inflight int) (*cmlClient, error) {
	conn, err := net.Dial("unix", sock)
	if err != nil {
		return nil, fmt.Errorf("organic: coreml_sock %s: %w", sock, err)
	}
	if inflight <= 0 {
		inflight = cmlDefault
	}
	c := &cmlClient{sock: sock, inflight: int64(inflight), conn: conn, w: bufio.NewWriterSize(conn, 1<<20),
		pending: map[uint32]chan cmlReply{}}
	c.lastLog.Store(time.Now().UnixNano())
	go c.readLoop(bufio.NewReaderSize(conn, 1<<20))
	return c, nil
}

func (c *cmlClient) fail(err error) {
	if c.dead.Swap(true) {
		return
	}
	fmt.Fprintf(os.Stderr, "organic: coreml bridge down (%v); answering everything in Go from now on\n", err)
	c.conn.Close()
	c.pmu.Lock()
	for id, ch := range c.pending {
		ch <- cmlReply{err: err}
		delete(c.pending, id)
	}
	c.pmu.Unlock()
}

func (c *cmlClient) readLoop(r *bufio.Reader) {
	var hdr [8]byte
	for {
		if _, err := io.ReadFull(r, hdr[:]); err != nil {
			c.fail(err)
			return
		}
		id, n := binary.LittleEndian.Uint32(hdr[:4]), binary.LittleEndian.Uint32(hdr[4:])
		var rep cmlReply
		if n == math.MaxUint32 {
			var l [4]byte
			io.ReadFull(r, l[:])
			msg := make([]byte, binary.LittleEndian.Uint32(l[:]))
			io.ReadFull(r, msg)
			rep.err = errors.New("coreml server: " + string(msg))
		} else {
			buf := make([]byte, int(n)*4*(1+cmlO))
			if _, err := io.ReadFull(r, buf); err != nil {
				c.fail(err)
				return
			}
			rep.vals = make([]float32, n)
			rep.logits = make([]float32, int(n)*cmlO)
			for i := range rep.vals {
				rep.vals[i] = math.Float32frombits(binary.LittleEndian.Uint32(buf[4*i:]))
			}
			off := 4 * int(n)
			for i := range rep.logits {
				rep.logits[i] = math.Float32frombits(binary.LittleEndian.Uint32(buf[off+4*i:]))
			}
		}
		c.pmu.Lock()
		ch := c.pending[id]
		delete(c.pending, id)
		c.pmu.Unlock()
		if ch != nil {
			ch <- rep
		}
	}
}

// admit reserves n rows of the in-flight budget (false: answer in Go).
func (c *cmlClient) admit(n int) bool {
	if c.dead.Load() || n == 0 {
		return false
	}
	if v := c.busy.Add(int64(n)); v > c.inflight && v != int64(n) { // a lone round is always admitted
		c.busy.Add(-int64(n))
		c.refused.Add(1)
		return false
	}
	return true
}

func putF32(b []byte, f []float32) []byte {
	for _, v := range f {
		b = binary.LittleEndian.AppendUint32(b, math.Float32bits(v))
	}
	return b
}

func putI32(b []byte, x []int32) []byte {
	for _, v := range x {
		b = binary.LittleEndian.AppendUint32(b, uint32(v))
	}
	return b
}

func zeros(b []byte, n int) []byte {
	for k := 0; k < n; k++ {
		b = append(b, 0)
	}
	return b
}

// eval sends rows (buffer row indices; every row has ntok <= 64 and nopt <= 32) as one request and writes each
// row's value and option logits (clamped below at -30, as the Go network and the Python bridge do) into e.sb.
// The caller has admitted len(rows). Returns false (nothing written) if the bridge failed.
func (c *cmlClient) eval(e *Env, name string, rows []int) bool {
	defer c.busy.Add(-int64(len(rows)))
	T, O := e.cfg.Tokens, e.cfg.Options
	b := e.b
	var small, large []int
	for _, i := range rows {
		if b.NTok[i] <= cmlTSmall {
			small = append(small, i)
		} else {
			large = append(large, i)
		}
	}
	id := c.nextID.Add(1)
	msg := make([]byte, 0, 64+len(rows)*(cmlTSmall*(TokNF+TokNI)*4+2048))
	msg = binary.LittleEndian.AppendUint32(msg, cmlMagic)
	msg = binary.LittleEndian.AppendUint32(msg, id)
	msg = append(msg, byte(len(name)))
	msg = append(msg, name...)
	msg = binary.LittleEndian.AppendUint32(msg, uint32(len(small)))
	msg = binary.LittleEndian.AppendUint32(msg, uint32(len(large)))
	for bi, grp := range [2][]int{small, large} {
		BT := cmlTSmall
		if bi == 1 {
			BT = cmlTLarge
		}
		for _, i := range grp { // tok_f
			nt := int(b.NTok[i])
			msg = putF32(msg, b.TokF[i*T*TokNF:i*T*TokNF+nt*TokNF])
			msg = zeros(msg, (BT-nt)*TokNF*4)
		}
		for _, i := range grp { // tok_i
			nt := int(b.NTok[i])
			msg = putI32(msg, b.TokI[i*T*TokNI:i*T*TokNI+nt*TokNI])
			msg = zeros(msg, (BT-nt)*TokNI*4)
		}
		for _, i := range grp {
			msg = binary.LittleEndian.AppendUint32(msg, uint32(b.NTok[i]))
		}
		for _, i := range grp {
			msg = putF32(msg, b.GloF[i*GloNF:(i+1)*GloNF])
		}
		for _, i := range grp {
			msg = putI32(msg, b.GloI[i*GloNI:(i+1)*GloNI])
		}
		for _, i := range grp { // opt_i
			no := int(b.NOpt[i])
			msg = putI32(msg, b.OptI[i*O*OptNI:i*O*OptNI+no*OptNI])
			msg = zeros(msg, (cmlO-no)*OptNI*4)
		}
		for _, i := range grp { // opt_f
			no := int(b.NOpt[i])
			msg = putF32(msg, b.OptF[i*O*OptNF:i*O*OptNF+no*OptNF])
			msg = zeros(msg, (cmlO-no)*OptNF*4)
		}
		for _, i := range grp {
			msg = binary.LittleEndian.AppendUint32(msg, uint32(b.NOpt[i]))
		}
	}
	ch := make(chan cmlReply, 1)
	c.pmu.Lock()
	c.pending[id] = ch
	c.pmu.Unlock()
	t0 := time.Now()
	c.wmu.Lock()
	_, err := c.w.Write(msg)
	if err == nil {
		err = c.w.Flush()
	}
	c.wmu.Unlock()
	if err != nil {
		c.fail(err)
	}
	rep := <-ch
	c.waitNs.Add(int64(time.Since(t0)))
	if rep.err != nil {
		if !c.dead.Load() {
			c.fail(rep.err)
		}
		return false
	}
	if len(rep.vals) != len(rows) {
		c.fail(fmt.Errorf("reply has %d rows, sent %d", len(rep.vals), len(rows)))
		return false
	}
	for k, i := range append(small, large...) {
		e.sb.Value[i] = rep.vals[k]
		no := int(b.NOpt[i])
		lg := e.sb.Logits[i*O : i*O+no]
		for j := range lg {
			v := rep.logits[k*cmlO+j]
			if v < -30 {
				v = -30
			}
			lg[j] = v
		}
	}
	c.rows.Add(int64(len(rows)))
	c.reqs.Add(1)
	c.maybeLog()
	return true
}

func (c *cmlClient) maybeLog() {
	now := time.Now().UnixNano()
	last := c.lastLog.Load()
	if now-last < int64(time.Minute) || !c.lastLog.CompareAndSwap(last, now) {
		return
	}
	rq := c.reqs.Load()
	fmt.Fprintf(os.Stderr, "organic: coreml rows %d in %d requests (mean wait %.1f ms), Go rows in bridged rounds %d, rounds refused %d\n",
		c.rows.Load(), rq, float64(c.waitNs.Load())/1e6/math.Max(float64(rq), 1), c.local.Load(), c.refused.Load())
}

// cmlName is the Core ML server's name for model m's network ("" when the bridge is off for it).
func (e *Env) cmlName(m int32) string {
	if e.cml == nil || int(m) >= len(e.cfg.CoreMLModels) {
		return ""
	}
	return e.cfg.CoreMLModels[m]
}

// cmlRound is playout.round's loop for a seat whose model has a Core ML name and no second-opinion, mixture,
// judge or rollout networks (those keep the Go path): rows step in lockstep and each step's rows go to the server
// when the in-flight budget allows, else to the Go network.
func (po *playout) cmlRound(sl *slot, m int32, name string) {
	e := po.e
	po.each(po.fill)
	var ask, send []int
	for po.live() > 0 {
		ask, send = ask[:0], send[:0]
		for _, w := range po.workers {
			for _, r := range w.rows {
				if r.job >= 0 && r.want != 0 {
					ask = append(ask, r.row)
					if e.b.NTok[r.row] <= cmlTLarge && e.b.NOpt[r.row] <= cmlO {
						send = append(send, r.row)
					}
				}
			}
		}
		sent := false
		if len(send) > 0 && e.cml.admit(len(send)) {
			sent = e.cml.eval(e, name, send)
		}
		if sent {
			po.cmlDone = po.cmlDone[:0]
			if cap(po.cmlDone) < len(e.sb.Value) {
				po.cmlDone = make([]bool, len(e.sb.Value))
			}
			po.cmlDone = po.cmlDone[:len(e.sb.Value)]
			for _, i := range send {
				po.cmlDone[i] = true
			}
			e.cml.local.Add(int64(len(ask) - len(send)))
		}
		po.each(func(w *poWorker) {
			for _, r := range w.rows {
				if r.job >= 0 && r.want != 0 {
					if sent && po.cmlDone[r.row] {
						po.cmlDone[r.row] = false
						w.st.CmlEvals++
					} else {
						e.goAnswer(r.row, m, &w.gs, int(r.want))
						w.st.GoEvals++
					}
					po.answer(w, r)
				}
			}
			po.fill(w)
		})
	}
}
