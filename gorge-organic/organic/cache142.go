package organic

// Exp 142: repeated network inputs inside play-out search. Two switches, both off by default (games unchanged):
//
//   - PlayoutCacheProbe counts, per searched move, how many of the Go network's play-out calls repeat an input that
//     the same worker (and, merged at the end of the move, any worker of the same search) already sent in this move,
//     by kind (policy ask / value ask), and times hashing and the forward pass. Count only: answers are untouched.
//   - PlayoutCacheMB > 0 gives every play-out worker a cache of network answers, cleared at each searched move and
//     bounded at that many MiB of stored inputs. A hit is used only if the stored input equals the row's input exactly
//     (every float and int the network reads); the cached logits and value are the network's own for that input, so
//     the policy draws, which still come from the row's own random stream, and every score are unchanged.
//
// Only the default play-out path (the searching seat's own Go network) is probed and cached; judges, second
// opinions, opponent mixtures and rollout networks answer as before.

import (
	"math"
	"time"
)

type c142entry struct {
	in     []uint32 // the exact input: counts, token floats/ints, summary, options, own deck
	nopt   int32
	value  float32
	logits []float32
}

type c142 struct {
	seen    map[uint64]int32 // probe: inputs seen this move (count)
	ents    map[uint64]*c142entry
	bytes   int
	scratch []uint32
}

func (c *c142) reset() {
	if c.seen != nil {
		clear(c.seen)
	}
	if c.ents != nil {
		clear(c.ents)
	}
	c.bytes = 0
}

// rowInput appends row i's exact network input (what goAnswerNet passes) to dst as 32-bit words.
func (e *Env) rowInput(dst []uint32, i int) []uint32 {
	T, O := e.cfg.Tokens, e.cfg.Options
	b := e.b
	nt, no := int(b.NTok[i]), int(b.NOpt[i])
	dst = append(dst[:0], uint32(nt), uint32(no))
	for _, v := range b.TokF[i*T*TokNF : (i*T+nt)*TokNF] {
		dst = append(dst, math.Float32bits(v))
	}
	for _, v := range b.TokI[i*T*TokNI : (i*T+nt)*TokNI] {
		dst = append(dst, uint32(v))
	}
	for _, v := range b.GloF[i*GloNF : (i+1)*GloNF] {
		dst = append(dst, math.Float32bits(v))
	}
	for _, v := range b.GloI[i*GloNI : (i+1)*GloNI] {
		dst = append(dst, uint32(v))
	}
	for _, v := range b.OptI[i*O*OptNI : (i*O+no)*OptNI] {
		dst = append(dst, uint32(v))
	}
	for _, v := range b.OptF[i*O*OptNF : (i*O+no)*OptNF] {
		dst = append(dst, math.Float32bits(v))
	}
	if b.DeckI != nil {
		for k := i * DeckK; k < (i+1)*DeckK && b.DeckI[k] != 0; k++ {
			dst = append(dst, uint32(b.DeckI[k]), math.Float32bits(b.DeckN[k]))
		}
	}
	return dst
}

func eqWords(a, b []uint32) bool {
	if len(a) != len(b) {
		return false
	}
	for k := range a {
		if a[k] != b[k] {
			return false
		}
	}
	return true
}

// goAnswer142 answers row r with model m's Go network, through the probe and the cache when they are on.
func (po *playout) goAnswer142(w *poWorker, r *poRow, m int32) {
	e, cfg := po.e, &po.e.cfg
	if !cfg.PlayoutCacheProbe && cfg.PlayoutCacheMB <= 0 {
		t := t254()
		e.goAnswer(r.row, m, &w.gs, int(r.want))
		if prof254On {
			shard254(&w.p254).batch(sitePoOne, 1, int(r.want)&WantLogits, time.Now().UnixNano()-t)
		}
		return
	}
	hit, key, in := po.get142(w, r, m)
	if hit {
		return
	}
	t2 := time.Now()
	e.goAnswer(r.row, m, &w.gs, int(r.want))
	w.st.Pc142FwdNs += time.Since(t2).Nanoseconds()
	if prof254On {
		shard254(&w.p254).batch(sitePoOne, 1, int(r.want)&WantLogits, time.Since(t2).Nanoseconds())
	}
	w.st.Pc142Fwd++
	po.put142(w, r, key, in)
}

// get142 is the probe and the cache lookup for row r (on only with PlayoutCacheProbe or PlayoutCacheMB): true when
// the cache answered the row (its wanted heads copied in). Otherwise the row's key and, with the cache on, a fresh
// copy of its exact input, for put142 once the network has answered.
func (po *playout) get142(w *poWorker, r *poRow, m int32) (bool, key310, []uint32) {
	e, cfg := po.e, &po.e.cfg
	i, st, kind := r.row, &w.st, 0
	if r.want == 2 {
		kind = 1
	}
	if cfg.CacheKey128 && !cfg.PlayoutCacheProbe { // exp 310
		t0 := time.Now()
		k := e.key310(i, e.gonets[m], int(r.want))
		st.Pc142Calls[kind]++
		ent, ok := po.c310.get(k)
		if ok {
			if r.want&WantLogits != 0 {
				copy(e.sb.Logits[i*cfg.Options:i*cfg.Options+int(e.b.NOpt[i])], ent.logits)
			}
			if r.want&WantValue != 0 {
				e.sb.Value[i] = ent.value
			}
			st.Pc142Hits[kind]++
		}
		st.Pc142HashNs += time.Since(t0).Nanoseconds()
		if ok {
			return true, k, nil
		}
		return false, k, noInput310
	}
	t0 := time.Now()
	// exp 154/250: only the wanted heads are computed and kept, so the want is part of the key
	key := e.rowHash(i) ^ e.deckHash(i)*0xC2B2AE3D27D4EB4F ^ uint64(m+1)*0x9E3779B97F4A7C15 ^ e.gen*0xD6E8FEB86659FD93 ^
		uint64(r.want)*0xA0761D6478BD642F
	c := &w.c142
	st.Pc142Calls[kind]++
	if cfg.PlayoutCacheProbe {
		if c.seen == nil {
			c.seen = make(map[uint64]int32, 1024)
		}
		if c.seen[key] > 0 {
			st.Pc142RepW[kind]++
		}
		c.seen[key]++
	}
	st.Pc142HashNs += time.Since(t0).Nanoseconds()
	if cfg.PlayoutCacheMB <= 0 {
		return false, key310{key}, nil
	}
	O, nopt := cfg.Options, int(e.b.NOpt[i])
	t1 := time.Now()
	c.scratch = e.rowInput(c.scratch, i)
	if ent := c.ents[key]; ent != nil {
		if int(ent.nopt) == nopt && eqWords(ent.in, c.scratch) {
			if r.want&WantLogits != 0 {
				copy(e.sb.Logits[i*O:i*O+nopt], ent.logits)
			}
			if r.want&WantValue != 0 {
				e.sb.Value[i] = ent.value
			}
			st.Pc142Hits[kind]++
			st.Pc142CmpNs += time.Since(t1).Nanoseconds()
			return true, key310{key}, nil
		}
		st.Pc142Collide++
	}
	st.Pc142CmpNs += time.Since(t1).Nanoseconds()
	return false, key310{key}, append([]uint32(nil), c.scratch...)
}

// put142 stores row r's answer (its wanted heads) under key, input in (from get142; nil: the cache is off).
func (po *playout) put142(w *poWorker, r *poRow, k key310, in []uint32) {
	e, cfg := po.e, &po.e.cfg
	if in == nil || cfg.PlayoutCacheMB <= 0 {
		return
	}
	i, st, c, key := r.row, &w.st, &w.c142, k[0]
	O, nopt := cfg.Options, int(e.b.NOpt[i])
	if cfg.CacheKey128 && !cfg.PlayoutCacheProbe {
		var lg []float32
		if r.want&WantLogits != 0 {
			lg = e.sb.Logits[i*O : i*O+nopt]
		}
		full, stored := po.c310.put(k, e.sb.Value[i], lg, cfg.PlayoutCacheMB)
		if full {
			st.Pc142Full++
		} else if stored {
			st.Pc142Stored++
		}
		st.Pc142Bytes = max(st.Pc142Bytes, po.c310.bytes.Load())
		return
	}
	size := 4*len(in) + 4*nopt + 64
	if c.bytes+size <= cfg.PlayoutCacheMB<<20 {
		if c.ents == nil {
			c.ents = make(map[uint64]*c142entry, 1024)
		}
		if _, ok := c.ents[key]; !ok {
			ent := &c142entry{in: in, nopt: int32(nopt), value: e.sb.Value[i]}
			if r.want&WantLogits != 0 {
				ent.logits = append([]float32(nil), e.sb.Logits[i*O:i*O+nopt]...)
			}
			c.ents[key] = ent
			c.bytes += size
			st.Pc142Stored++
		}
	} else {
		st.Pc142Full++
	}
	st.Pc142Bytes = max(st.Pc142Bytes, int64(c.bytes))
}

// end142 closes a searched move for the probe and the cache: inputs repeated across the search's workers (what one
// shared cache could add), then every worker's maps are cleared.
func (po *playout) end142(st *Stats) {
	cfg := &po.e.cfg
	po.c310.reset()
	po.look310.reset()
	if cfg.LookCacheMB > 0 { // exp 251: the imagined games' look caches live for one searched move too
		for _, w := range po.workers {
			if w.look != nil {
				w.look.c251.reset()
			}
		}
	}
	if !cfg.PlayoutCacheProbe && cfg.PlayoutCacheMB <= 0 {
		return
	}
	if cfg.PlayoutCacheProbe {
		var calls, distinct int64
		all := make(map[uint64]struct{}, 4096)
		for _, w := range po.workers {
			for k, n := range w.c142.seen {
				calls += int64(n)
				all[k] = struct{}{}
			}
		}
		distinct = int64(len(all))
		st.Pc142RepM += calls - distinct
		st.Pc142Moves++
	}
	for _, w := range po.workers {
		st.Pc142Bytes = max(st.Pc142Bytes, int64(w.c142.bytes))
		w.c142.reset()
	}
}
