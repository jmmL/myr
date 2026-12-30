package organic

// Exp 251: an exact-input cache for the look-ahead player's network calls (look202.go lookNext), the bulk of a8's
// search forwards (142's cache never sees them). Config.LookCacheMB > 0 gives every look scratch (one per play-out
// worker, one per raw-look seat) a cache of the value at each input it scored, bounded at that many MiB of stored
// inputs: a hit only when the stored input equals the row's input word for word (every float and int the network
// reads), so the value is the network's own for that input and every look, sample and game is unchanged. Imagined
// games' caches are cleared at the end of each searched move (end142), raw looks' at each raw look decision.

import (
	"time"
	"unsafe"
)

// lookForward251 is forwardRow(row, net, ..., WantValue) through ls's cache when Config.LookCacheMB > 0.
func (e *Env) lookForward251(ls *lookScratch, row int, net *GoNet, st *Stats) float32 {
	if e.cfg.LookCacheMB <= 0 {
		t := t254()
		v := e.forwardRow(row, net, &ls.gs, ls.logits, WantValue)
		if prof254On {
			shard254(&ls.p254).batch(siteLookOne, 1, 0, time.Now().UnixNano()-t)
		}
		return v
	}
	hit, v, key, in := e.get251(ls, row, net, st)
	if hit {
		return v
	}
	t0 := time.Now()
	v = e.forwardRow(row, net, &ls.gs, ls.logits, WantValue)
	st.Lc251FwdNs += time.Since(t0).Nanoseconds()
	if prof254On {
		shard254(&ls.p254).batch(siteLookOne, 1, 0, time.Since(t0).Nanoseconds())
	}
	st.Lc251Fwd++
	e.put251(ls, key, in, v, st)
	return v
}

// get251 looks row's input up in ls's cache (on only with Config.LookCacheMB > 0): the value on a hit; otherwise the
// key and a fresh copy of the exact input, for put251 once the network has answered.
func (e *Env) get251(ls *lookScratch, row int, net *GoNet, st *Stats) (bool, float32, key310, []uint32) {
	c := &ls.c251
	if e.cfg.CacheKey128 { // exp 310
		k := e.key310(row, net, kindLook310)
		st.Lc251Calls++
		if ent, ok := ls.c310.get(k); ok {
			st.Lc251Hits++
			return true, ent.value, k, nil
		}
		return false, 0, k, noInput310
	}
	key := e.rowHash(row) ^ e.deckHash(row)*0xC2B2AE3D27D4EB4F ^ uint64(uintptr(unsafe.Pointer(net)))*0x9E3779B97F4A7C15 ^
		e.gen*0xD6E8FEB86659FD93
	st.Lc251Calls++
	c.scratch = e.rowInput(c.scratch, row)
	if ent := c.ents[key]; ent != nil {
		if eqWords(ent.in, c.scratch) {
			st.Lc251Hits++
			return true, ent.value, key310{key}, nil
		}
		st.Lc251Collide++
	}
	return false, 0, key310{key}, append([]uint32(nil), c.scratch...)
}

// put251 stores value v for input in under key (in from get251).
func (e *Env) put251(ls *lookScratch, k key310, in []uint32, v float32, st *Stats) {
	c, mb, key := &ls.c251, e.cfg.LookCacheMB, k[0]
	if e.cfg.CacheKey128 {
		if full, _ := ls.c310.put(k, v, nil, mb); full {
			st.Lc251Full++
		}
		st.Lc251Bytes = max(st.Lc251Bytes, ls.c310.bytes.Load())
		return
	}
	size := 4*len(in) + 64
	if c.bytes+size <= mb<<20 {
		if c.ents == nil {
			c.ents = make(map[uint64]*c142entry, 1024)
		}
		if _, ok := c.ents[key]; !ok {
			c.ents[key] = &c142entry{in: in, value: v}
			c.bytes += size
		}
	} else {
		st.Lc251Full++
	}
	st.Lc251Bytes = max(st.Lc251Bytes, int64(c.bytes))
}
