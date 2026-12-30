package organic

// Exp 310: the play-out search's answer caches (142's for the imagined moves, 251's for the looks) keyed by a 128-bit
// hash of the exact network input instead of the input itself (Config.CacheKey128, off by default).
//
// Why: an entry of the exact-input caches is 4-8 KB, so the 4 MiB the crown gives them holds under a thousand answers.
// A quick move never fills that; a slow one (hundreds of thousands of looks) fills it in its first few worlds, and from
// then on asks the network again for positions it has already scored. Hashed, an entry is about 48 bytes, so the same
// budget holds about 87,000.
//
//   - A hit needs all 128 bits equal. For a hash that behaves as random, two different inputs of one search share a key with
//     probability about n^2 / 2^129: under 1e-26 for a million inputs. The caches are emptied after each searched move.
//   - A value-only ask (every look, the play-outs' last positions) leaves the option fields out of its key: the value
//     head never reads them (exp 263; TestCacheKey128Inputs). Policy asks keep them.
//   - The search's workers share one table (64 locked shards), so with several threads a position scored by one is a
//     hit for all. Looks and play-outs keep separate kinds: a look's value comes from a one-position forward, a
//     play-out's from a batch, which Accelerate may sum in another order.
//   - The key holds the network, the environment's generation, the kind and the network's own input words, nothing else:
//     no hidden card can enter it (the inputs are the deciding seat's view).
//
// Answers, and so moves and games, are those of the exact-input caches (TestCacheKey128, on the loop forward). With
// PlayoutBatch under Accelerate more hits make smaller batches, whose sums can differ in the last bit, as with any change
// of batch.

import (
	"math/bits"
	"sync"
	"sync/atomic"
	"unsafe"
)

const (
	shards310    = 64
	entryBytes   = 48   // budget per entry: 16 key, 4 value, a slice header, map overhead (logits are added)
	kindLook310  = 4    // key kinds beside WantLogits / WantValue / WantBoth
	keepMap310   = 8192 // a reset frees the tables of a search that stored more than this
	h310a, h310b = 0x9E3779B97F4A7C15, 0xE7037ED1A0B428DB
	h310c, h310d = 0x8EBC6AF09C88C6E3, 0x589965CC75374CC3
)

type key310 [2]uint64

// noInput310 stands for "ask the network, then store" where the exact-input caches return a copy of the input.
var noInput310 = []uint32{}

// resetCache empties a look scratch's cache in whichever form it has.
func (ls *lookScratch) resetCache() {
	ls.c251.reset()
	ls.c310.reset()
}

type ent310 struct {
	value  float32
	logits []float32
}

type cache310 struct {
	bytes  atomic.Int64
	shards [shards310]struct {
		mu sync.Mutex
		m  map[key310]ent310
		_  [48]byte // one shard per cache line
	}
}

// reset empties the cache (no worker may be using it).
func (c *cache310) reset() {
	if c == nil || c.bytes.Load() == 0 {
		return
	}
	c.bytes.Store(0)
	for i := range c.shards {
		if s := &c.shards[i]; len(s.m) > keepMap310/shards310 { // clearing a large table costs its size, on every later quick move too
			s.m = nil
		} else {
			clear(s.m)
		}
	}
}

func (c *cache310) get(k key310) (ent310, bool) {
	s := &c.shards[k[0]%shards310]
	s.mu.Lock()
	e, ok := s.m[k]
	s.mu.Unlock()
	return e, ok
}

// put stores an answer within mb MiB: full when it did not fit, stored when it is new. logits are copied.
func (c *cache310) put(k key310, value float32, logits []float32, mb int) (full, stored bool) {
	size := int64(entryBytes + 4*len(logits))
	s := &c.shards[k[0]%shards310]
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := s.m[k]; ok {
		return false, false
	}
	if c.bytes.Add(size) > int64(mb)<<20 {
		c.bytes.Add(-size)
		return true, false
	}
	if s.m == nil {
		s.m = make(map[key310]ent310, 64)
	}
	s.m[k] = ent310{value: value, logits: append([]float32(nil), logits...)}
	return false, true
}

// mix310 folds words p[:n] (32-bit) into h, four at a time: two multiply-fold lanes with their own constants.
func mix310(h key310, p unsafe.Pointer, n int) key310 {
	a, b := h[0], h[1]
	for ; n >= 4; n -= 4 {
		x, y := *(*uint64)(p), *(*uint64)(unsafe.Add(p, 8))
		p = unsafe.Add(p, 16)
		a, b = fold310(x^h310a^a, y^h310b)^bits.RotateLeft64(a, 23), fold310(x^h310c, y^h310d^b)^bits.RotateLeft64(b, 41)
	}
	if n > 0 {
		var w [4]uint32
		copy(w[:], unsafe.Slice((*uint32)(p), n))
		x, y := uint64(w[0])|uint64(w[1])<<32, uint64(w[2])|uint64(n)<<32
		a, b = fold310(x^h310a^a, y^h310b)^bits.RotateLeft64(a, 23), fold310(x^h310c, y^h310d^b)^bits.RotateLeft64(b, 41)
	}
	return key310{a, b}
}

func fold310(x, y uint64) uint64 {
	hi, lo := bits.Mul64(x, y)
	return hi ^ lo
}

func mixF310(h key310, f []float32) key310 {
	if len(f) == 0 {
		return h
	}
	return mix310(h, unsafe.Pointer(&f[0]), len(f))
}

func mixI310(h key310, v []int32) key310 {
	if len(v) == 0 {
		return h
	}
	return mix310(h, unsafe.Pointer(&v[0]), len(v))
}

// key310 is the key of Buffers row i asked of network net for kind (WantLogits, WantValue, WantBoth or kindLook310).
func (e *Env) key310(i int, net *GoNet, kind int) key310 {
	T, O := e.cfg.Tokens, e.cfg.Options
	b := e.b
	nt, no, nd := int(b.NTok[i]), int(b.NOpt[i]), 0
	if kind&WantLogits == 0 {
		no = 0
	}
	if b.DeckI != nil {
		for k := i * DeckK; k < (i+1)*DeckK && b.DeckI[k] != 0; k++ {
			nd++
		}
	}
	h := key310{uint64(uintptr(unsafe.Pointer(net))) ^ uint64(kind)<<56, e.gen}
	h = mixI310(h, []int32{int32(nt), int32(no), int32(nd), int32(kind)})
	h = mixF310(h, b.TokF[i*T*TokNF:(i*T+nt)*TokNF])
	h = mixI310(h, b.TokI[i*T*TokNI:(i*T+nt)*TokNI])
	h = mixF310(h, b.GloF[i*GloNF:(i+1)*GloNF])
	h = mixI310(h, b.GloI[i*GloNI:(i+1)*GloNI])
	if no > 0 {
		h = mixI310(h, b.OptI[i*O*OptNI:(i*O+no)*OptNI])
		h = mixF310(h, b.OptF[i*O*OptNF:(i*O+no)*OptNF])
	}
	if nd > 0 {
		h = mixI310(h, b.DeckI[i*DeckK:i*DeckK+nd])
		h = mixF310(h, b.DeckN[i*DeckK:i*DeckK+nd])
	}
	return key310{fold310(h[0]^h310c, h[1]^h310a), fold310(h[1]^h310b, h[0]^h310d)}
}
