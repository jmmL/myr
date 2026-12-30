package organic

// Exp 252: a play-out worker's network asks in one call. With PlayoutBatch on, each pass over a worker's rows first
// collects every row waiting on the searching seat's own Go network (the default play-out path; judges, second
// opinions, opponent mixtures and rollout networks still answer one at a time), answers them with one ForwardRows
// call (the 142 cache in front: hits and repeats within the pass never reach the network), then moves every row on
// in the same order as before. Each row's answer is the network's own for its input and each row draws from its own
// random stream, so games are unchanged up to the last bits of a product summed in another order (Accelerate); with
// the loop or plain-Go products they are identical (TestPlayoutBatch252).

import "time"

type batch252 struct {
	bs            GoBatchScratch
	rows, want    []int32
	ask           []*poRow   // rows sent to the network, in rows' order
	keys          []key310   // their 142 keys
	ins           [][]uint32 // their exact inputs (142 cache on)
	pend          []*poRow   // every row answered this pass, in order
	dupR, dupFrom []*poRow   // rows answered by an identical ask in the same batch (142 cache on)
	first         map[uint64]int
}

// bufSrc: the Env's Buffers rows as ForwardRows reads them.
func (e *Env) bufSrc() rowsSrc {
	b := e.b
	s := rowsSrc{T: e.cfg.Tokens, O: e.cfg.Options, tf: b.TokF, gf: b.GloF, of: b.OptF, ti: b.TokI, gi: b.GloI,
		oi: b.OptI, ntok: b.NTok, nopt: b.NOpt, logits: e.sb.Logits, value: e.sb.Value}
	if b.DeckI != nil {
		s.deckK, s.deckI, s.deckN = DeckK, b.DeckI, b.DeckN
	}
	return s
}

// answerBatch252 is one pass of the in-Go worker loop (playout.round) with the default path batched; other answers
// go through other(r), which answers r as the one-at-a-time loop would and reports false when r is the default path.
func (po *playout) answerBatch252(w *poWorker, m int32, other func(r *poRow) bool) {
	e, cfg := po.e, &po.e.cfg
	bt := &w.b252
	bt.rows, bt.want, bt.ask, bt.keys, bt.ins = bt.rows[:0], bt.want[:0], bt.ask[:0], bt.keys[:0], bt.ins[:0]
	bt.pend, bt.dupR, bt.dupFrom = bt.pend[:0], bt.dupR[:0], bt.dupFrom[:0]
	c142 := cfg.PlayoutCacheProbe || cfg.PlayoutCacheMB > 0
	if c142 && cfg.PlayoutCacheMB > 0 {
		if bt.first == nil {
			bt.first = make(map[uint64]int, 64)
		}
		clear(bt.first)
	}
	for _, r := range w.rows {
		if r.job < 0 || r.want == 0 {
			continue
		}
		bt.pend = append(bt.pend, r)
		if other(r) {
			continue
		}
		var key key310
		var in []uint32
		if c142 {
			var hit bool
			if hit, key, in = po.get142(w, r, m); hit {
				continue
			}
			if in != nil {
				if j, ok := bt.first[key[0]]; ok && bt.keys[j] == key && eqWords(bt.ins[j], in) && e.b.NOpt[bt.ask[j].row] == e.b.NOpt[r.row] {
					bt.dupR, bt.dupFrom = append(bt.dupR, r), append(bt.dupFrom, bt.ask[j])
					kind := 0
					if r.want == 2 {
						kind = 1
					}
					w.st.Pc142Hits[kind]++
					continue
				}
				bt.first[key[0]] = len(bt.ask)
			}
		}
		bt.rows, bt.want = append(bt.rows, int32(r.row)), append(bt.want, int32(r.want))
		bt.ask, bt.keys, bt.ins = append(bt.ask, r), append(bt.keys, key), append(bt.ins, in)
	}
	if len(bt.ask) > 0 {
		t0 := time.Now()
		src := e.bufSrc()
		e.gonets[m].ForwardRows(&bt.bs, &src, bt.rows, bt.want)
		if prof254On {
			pol := 0
			for _, x := range bt.want {
				if x&WantLogits != 0 {
					pol++
				}
			}
			shard254(&w.p254).batch(sitePoBatch, len(bt.ask), pol, time.Since(t0).Nanoseconds())
		}
		if po.slow != nil && cfg.SlowGames { // exp 297: the call shared equally among its rows
			dn := time.Since(t0).Nanoseconds() / int64(len(bt.ask))
			for _, r := range bt.ask {
				r.sg.NetNs += dn
				r.sg.Ns += dn
			}
		}
		w.st.B252Calls++
		w.st.B252Rows += int64(len(bt.ask))
		if c142 {
			w.st.Pc142FwdNs += time.Since(t0).Nanoseconds()
			w.st.Pc142Fwd += int64(len(bt.ask))
			for j, r := range bt.ask {
				po.put142(w, r, bt.keys[j], bt.ins[j])
			}
		}
		O := cfg.Options
		for j, r := range bt.dupR {
			f := bt.dupFrom[j]
			if r.want&WantLogits != 0 {
				no := int(e.b.NOpt[r.row])
				copy(e.sb.Logits[r.row*O:r.row*O+no], e.sb.Logits[f.row*O:f.row*O+no])
			}
			if r.want&WantValue != 0 {
				e.sb.Value[r.row] = e.sb.Value[f.row]
			}
		}
	}
	for _, r := range bt.pend {
		w.st.GoEvals++
		po.answer(w, r)
	}
}
