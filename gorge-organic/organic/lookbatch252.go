package organic

// Exp 252 (look): the look-ahead player's network calls for one decision in one batched call. With Config.LookBatch,
// lookValues plays every (world, option) copy on to its next decision first, copying each position that needs the
// network into a staging area laid out like Buffers rows, then scores all of them with one ForwardRows call (value
// head only) and sums the scores in the same (world, option) order as before, so every look value, sample and game
// is unchanged up to the last bits of a product summed in another order (Accelerate; identical on the loop and
// plain-Go paths, TestLookBatch252). 251's cache, when on, answers repeats before they are staged.

import (
	"time"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/search"
)

type lookStage struct {
	src       rowsSrc
	cap       int
	idx, want []int32
	keys      []key310
	ins       [][]uint32
	bs        GoBatchScratch
	pend      []lookPend
}

// lookPend: one (world, option) copy's score: ready (s < 0) or the s-th staged position's value, flipped for the
// opponent's decision.
type lookPend struct {
	j, s int32
	flip bool
	v    float64
}

// stageGrow makes room for n staged positions (keeps the ones staged).
func (e *Env) stageGrow(g *lookStage, n int) {
	if n <= g.cap {
		return
	}
	n = max(n, 2*g.cap, 8)
	T, O := e.cfg.Tokens, e.cfg.Options
	s := &g.src
	growF := func(a []float32, per int) []float32 { b := make([]float32, n*per); copy(b, a); return b }
	growI := func(a []int32, per int) []int32 { b := make([]int32, n*per); copy(b, a); return b }
	s.T, s.O = T, O
	s.tf, s.ti = growF(s.tf, T*TokNF), growI(s.ti, T*TokNI)
	s.gf, s.gi = growF(s.gf, GloNF), growI(s.gi, GloNI)
	s.of, s.oi = growF(s.of, O*OptNF), growI(s.oi, O*OptNI) // never read (value only); ForwardBatch slices them
	s.ntok, s.nopt = growI(s.ntok, 1), growI(s.nopt, 1)
	s.value, s.logits = growF(s.value, 1), growF(s.logits, O)
	if e.b.DeckI != nil {
		s.deckK = DeckK
		s.deckI, s.deckN = growI(s.deckI, DeckK), growF(s.deckN, DeckK)
	}
	g.cap = n
}

// stageRow copies Buffers row i's network inputs (value head) into staging slot k.
func (e *Env) stageRow(g *lookStage, i, k int) {
	T := e.cfg.Tokens
	b, s := e.b, &g.src
	nt := int(b.NTok[i])
	copy(s.tf[k*T*TokNF:k*T*TokNF+nt*TokNF], b.TokF[i*T*TokNF:i*T*TokNF+nt*TokNF])
	copy(s.ti[k*T*TokNI:k*T*TokNI+nt*TokNI], b.TokI[i*T*TokNI:i*T*TokNI+nt*TokNI])
	copy(s.gf[k*GloNF:(k+1)*GloNF], b.GloF[i*GloNF:(i+1)*GloNF])
	copy(s.gi[k*GloNI:(k+1)*GloNI], b.GloI[i*GloNI:(i+1)*GloNI])
	s.ntok[k], s.nopt[k] = b.NTok[i], 0
	if s.deckK > 0 {
		copy(s.deckI[k*DeckK:(k+1)*DeckK], b.DeckI[i*DeckK:(i+1)*DeckK])
		copy(s.deckN[k*DeckK:(k+1)*DeckK], b.DeckN[i*DeckK:(i+1)*DeckK])
	}
}

// stageRowBytes: the bytes stageRow copies for Buffers row i (exp 254 counters).
func (e *Env) stageRowBytes(i int) int {
	nt := int(e.b.NTok[i])
	n := 4 * (nt*(TokNF+TokNI) + GloNF + GloNI + 2)
	if e.b.DeckI != nil {
		n += 8 * DeckK
	}
	return n
}

// lookValuesBatch is lookValues with the network calls batched (Config.LookBatch).
func (e *Env) lookValuesBatch(ls *lookScratch, row int, s *dirac.State, d *dirac.Decision, opts []dirac.Action,
	net *GoNet, K int, seed uint64, st *Stats) {
	seat := d.Player
	n := len(opts)
	g := &ls.stage
	g.pend, g.idx, g.want, g.keys, g.ins = g.pend[:0], g.idx[:0], g.want[:0], g.keys[:0], g.ins[:0]
	cache := e.cfg.LookCacheMB > 0
	for k := 0; k < K; k++ {
		wa, wb := search.RedealSeed(seed, k)
		ls.deal(s, seat, wa, wb)
		for j := 0; j < n; j++ {
			w := &ls.world
			a1, ok := ls.option(s, opts[j])
			if !ok {
				st.LookMiss++
				continue
			}
			w.Apply(a1)
			p := lookPend{j: int32(j), s: -1}
			v, ended, enc := e.lookStep(ls, row, seat, st)
			if ended && gameStopped(w) { // exp 298
				st.LookStalls++
				if e.cfg.StallSkip {
					st.LookEnds++
					continue
				}
			}
			switch {
			case ended:
				st.LookEnds++
				p.v = v
			case !enc:
				p.v = v // forced-step cap: 0.5
			default:
				st.LookEvals++
				p.flip = ls.d.Player != seat
				var key key310
				var in []uint32
				if cache {
					var hit bool
					var hv float32
					if hit, hv, key, in = e.get251(ls, row, net, st); hit {
						p.v = lookScore(hv, p.flip)
						break
					}
				}
				q := len(g.idx)
				e.stageGrow(g, q+1)
				e.stageRow(g, row, q)
				if prof254On {
					shard254(&ls.p254).stageBytes.Add(int64(e.stageRowBytes(row)))
				}
				g.idx, g.want = append(g.idx, int32(q)), append(g.want, WantValue)
				g.keys, g.ins = append(g.keys, key), append(g.ins, in)
				p.s = int32(q)
			}
			g.pend = append(g.pend, p)
		}
	}
	if len(g.idx) > 0 {
		t0 := time.Now()
		net.ForwardRows(&g.bs, &g.src, g.idx, g.want)
		if prof254On {
			shard254(&ls.p254).batch(siteLookBatch, len(g.idx), 0, time.Since(t0).Nanoseconds())
		}
		st.Lb252Calls++
		st.Lb252Rows += int64(len(g.idx))
		if cache {
			st.Lc251FwdNs += time.Since(t0).Nanoseconds()
			st.Lc251Fwd += int64(len(g.idx))
			for q := range g.idx {
				e.put251(ls, g.keys[q], g.ins[q], g.src.value[q], st)
			}
		}
	}
	for _, p := range g.pend {
		v := p.v
		if p.s >= 0 {
			v = lookScore(g.src.value[p.s], p.flip)
		}
		ls.v[p.j] += v
		ls.cnt[p.j]++
	}
}

// lookScore: a network value (tanh, for the deciding seat) as a score in [0, 1] for the looking seat.
func lookScore(value float32, flip bool) float64 {
	v := float64(value)
	if flip {
		v = -v
	}
	return (v + 1) / 2
}

// lookStep runs ls.world to its next decision with two or more options: the score if the game ended (true, false),
// 0.5 if the forced-step cap was hit (false, false), or (false, true) with the decision (ls.d) encoded in row.
func (e *Env) lookStep(ls *lookScratch, row int, seat uint8, st *Stats) (float64, bool, bool) {
	w, d := &ls.world, &ls.d
	if prof254On {
		p := shard254(&ls.p254)
		t := time.Now().UnixNano()
		defer func() { p.ph(siteLook, phForced, t) }() // forced steps, encode excluded (t moves past it)
		defer func() { t += ls.encNs; ls.encNs = 0 }()
	}
	for step := 0; step < lookMaxForced; step++ {
		w.StepInto(d)
		if d.Kind == dirac.DkNone || w.Over() {
			switch w.Winner() {
			case int8(seat):
				return 1, true, false
			case -1:
				return 0.5, true, false
			}
			return 0, true, false
		}
		if d.N == 1 {
			w.Apply(d.Options[0])
			continue
		}
		if prof254On {
			p := shard254(&ls.p254)
			te := time.Now().UnixNano()
			e.encodeAt(ls.sub, w, d, row, st)
			ls.encNs = p.ph(siteLook, phEncode, te) - te
			p.decisions[siteLook].Add(1)
			return 0, false, true
		}
		e.encodeAt(ls.sub, w, d, row, st)
		return 0, false, true
	}
	return 0.5, false, false
}
