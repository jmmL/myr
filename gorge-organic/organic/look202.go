package organic

// Exp 202: the look-ahead player. A move of a model seat samples from
//
//	logits(o) + V(o) / tau
//
// where V(o) is the seat's own network's value one decision after option o: the option is played on K copies of the
// game whose unseen cards are re-dealt from the deciding seat's view exactly as play-out search deals its worlds (own
// library re-shuffled; the opponent's hidden cards from the closed list), the copy runs on through forced
// single-option steps to the next decision of either seat, and the network's value there scores it for the deciding
// seat (flipped when the opponent decides next; a finished game scores 1 / 0 / 0.5). All options share the same K
// worlds (paired). This is exp 167's one-step scoring (risk.go on claude/167-risk) turned into a player.
//
// Two places:
//   - raw moves (Config.LookTau[model] > 0, LookK worlds, default 4): modelSeat.raw, search mode with the model's
//     network in Go (GoNet). Mulligans and bottoming stay raw (the crown's opening).
//   - the imagined games of a play-out search (Config.PlayoutLookTau[model] > 0, PlayoutLookK worlds, default 1):
//     every imagined decision with two or more options, both seats, in place of the plain policy sample.
//
// Hidden cards never leak: the real (or imagined) game's unseen cards are re-dealt before the option is played, so
// whether the opponent can respond (the engine skips a seat with no response) is read from a dealt hand, not the real
// one (TestLookHiddenSwap). Each look draws its worlds from a seed of its own (the game seed and step for raw moves,
// the play-out row's stream for imagined ones), never from the slot's random stream.

import (
	"math"
	"time"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/search"
)

const lookMaxForced = 4000

// lookScratch is one goroutine's look-ahead scratch: a world, an encoder slot (its states are worlds), a dealer.
type lookScratch struct {
	base   dirac.State    // the decision's current world, dealt and posed once (deal)
	d0     dirac.Decision // base's pending decision
	world  dirac.State    // base with one option played
	d      dirac.Decision
	sub    *slot
	dealer *search.Searcher
	acts   []dirac.Action
	v      []float64
	cnt    []int
	logits []float32
	gs     GoScratch
	c251   c142      // exp 251: exact-input value cache (Config.LookCacheMB)
	c310   *cache310 // exp 310: its form under Config.CacheKey128, shared by a play-out search's workers
	stage  lookStage // exp 252: the decision's look positions, batched (Config.LookBatch)
	p254   *p254     // exp 254 counters
	encNs  int64     // exp 254: the last lookStep's encode time (kept out of its forced-steps time)
	x247   *ext247   // exp 247: the extended look's state (look247.go)
}

func (e *Env) newLookScratch(m int32) *lookScratch {
	opts := search.DefaultOptions()
	opts.Sims = 1
	opts.ClosedList = true
	opts.Clairvoyant = e.clairvoyant(m)                            // exp 194: per seat
	if int(m) < len(e.cfg.LookDealSame) && e.cfg.LookDealSame[m] { // exp 328
		opts.UnbiasedDeal, opts.KeepSeen = e.unbiasedDeal(m), e.seenWorlds(m)
	}
	pool := dirac.NewForkPool()
	ls := &lookScratch{sub: &slot{e: e, optMap: make([]int, e.cfg.Options), world: true, clair: opts.Clairvoyant},
		dealer: search.NewSearcher(opts, nil, nil), logits: make([]float32, e.cfg.Options)}
	ls.dealer.UseForkPool(pool)
	ls.base.UseForkPool(pool)
	ls.world.UseForkPool(pool)
	ls.sub.canon = e.canonCombat(m) // exp 267
	ls.sub.reader = uint8(m) + 1
	if e.cfg.CacheKey128 {
		ls.c310 = new(cache310)
	}
	return ls
}

// deal puts s with its cards unseen by seat re-dealt from (wa, wb) into ls.base and poses its decision. Every option of
// the decision starts from this one world (option), since a deal depends only on the game, the seat and (wa, wb).
func (ls *lookScratch) deal(s *dirac.State, seat uint8, wa, wb uint64) {
	t := t254()
	ls.base.CopyFrom(s)
	var pp *p254
	if prof254On {
		pp = shard254(&ls.p254)
		pp.copied(siteLook, s.CopySize())
		t = pp.ph(siteLook, phCopy, t)
	}
	ls.dealer.DealWorld(&ls.base, seat, wa, wb)
	if pp != nil {
		t = pp.ph(siteLook, phDeal, t)
	}
	ls.base.StepInto(&ls.d0)
	if pp != nil {
		pp.ph(siteLook, phRebuild, t)
	}
}

// option copies the dealt world into ls.world and finds s's move a among its options (false: not legal there).
func (ls *lookScratch) option(s *dirac.State, a dirac.Action) (dirac.Action, bool) {
	t := t254()
	ls.world.CopyFrom(&ls.base)
	var pp *p254
	if prof254On {
		pp = shard254(&ls.p254)
		pp.copied(siteLook, ls.base.CopySize())
		t = pp.ph(siteLook, phCopy, t)
	}
	a1, ok := matchMove(s, &ls.world, &ls.d0, a)
	if pp != nil {
		pp.ph(siteLook, phMatch, t)
	}
	return a1, ok
}

// lookTau: model m's raw look-ahead temperature (0: off).
func (e *Env) lookTau(m int32) float64 {
	if int(m) < len(e.cfg.LookTau) {
		return e.cfg.LookTau[m]
	}
	return 0
}

// playoutLookTau: model m's imagined-game look-ahead temperature (0: off).
func (e *Env) playoutLookTau(m int32) float64 {
	if int(m) < len(e.cfg.PlayoutLookTau) {
		return e.cfg.PlayoutLookTau[m]
	}
	return 0
}

func lookSkip(d *dirac.Decision) bool {
	return d.N < 2 || d.Kind == dirac.DkMulligan || d.Kind == dirac.DkChoose && d.Sub == dirac.ChBottom
}

// lookValues scores each option of decision (s, d), given in encoded order by opts, for the deciding seat: the mean
// over K re-dealt worlds of net's value at the next decision. root names the game (matchup, deal, seats) for the
// encoder; row is a buffer row this goroutine owns (its input arrays are overwritten). Options that were not legal in
// any world score the mean of the others. Returns ls.v[:len(opts)].
func (e *Env) lookValues(ls *lookScratch, root *slot, row int, s *dirac.State, d *dirac.Decision, opts []dirac.Action,
	net *GoNet, K int, seed uint64, st *Stats) []float64 {
	sub := ls.sub
	sub.m, sub.key, sub.deal, sub.learner, sub.seatRep = root.m, root.key, root.deal, root.learner, root.seatRep
	sub.game, sub.starter, sub.startPl = root.game, root.starter, root.startPl
	seat := d.Player
	sub.worldRoot = int8(seat)
	ls.dealer.Belief = root.m.belief
	n := len(opts)
	ls.v = append(ls.v[:0], make([]float64, n)...)
	ls.cnt = append(ls.cnt[:0], make([]int, n)...)
	batch := e.cfg.LookBatch && net != nil && !ls.extOn() // exp 252: one network call for the whole decision
	if batch {
		e.lookValuesBatch(ls, row, s, d, opts, net, K, seed, st)
	}
	for k := 0; k < K && !batch; k++ {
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
			var v float64
			var ended bool
			if ls.extOn() { // exp 247
				var none bool
				if v, ended, none = e.lookNextExt(ls, row, seat, net, st); none {
					continue
				}
			} else {
				v, ended = e.lookNext(ls, row, seat, net, st)
			}
			if ended {
				st.LookEnds++
				if gameStopped(w) { // exp 298
					st.LookStalls++
					if e.cfg.StallSkip {
						continue
					}
				}
			}
			ls.v[j] += v
			ls.cnt[j]++
		}
	}
	var sum float64
	var got int
	for j := 0; j < n; j++ {
		if ls.cnt[j] > 0 {
			ls.v[j] /= float64(ls.cnt[j])
			sum += ls.v[j]
			got++
		}
	}
	fill := 0.5
	if got > 0 {
		fill = sum / float64(got)
	}
	for j := 0; j < n; j++ {
		if ls.cnt[j] == 0 {
			ls.v[j] = fill
		}
	}
	return ls.v[:n]
}

// lookNext runs ls.world to its next decision with two or more options and scores it for seat (true: it ended).
func (e *Env) lookNext(ls *lookScratch, row int, seat uint8, net *GoNet, st *Stats) (float64, bool) {
	v, ended, enc := e.lookStep(ls, row, seat, st)
	if !enc {
		return v, ended
	}
	value := e.lookForward251(ls, row, net, st) // the look reads only the value (exp 154); exp 251 cache
	st.LookEvals++
	return lookScore(value, ls.d.Player != seat), false
}

// forwardRow runs net on row i's inputs (value returned, tanh for the row's deciding seat; logits into lg), computing
// only the heads in want (exp 153/154).
func (e *Env) forwardRow(i int, net *GoNet, gs *GoScratch, lg []float32, want int) float32 {
	T, O := e.cfg.Tokens, e.cfg.Options
	b := e.b
	nopt := max(int(b.NOpt[i]), 1)
	return net.ForwardWant(gs, want, b.TokF[i*T*TokNF:(i+1)*T*TokNF], b.TokI[i*T*TokNI:(i+1)*T*TokNI],
		int(b.NTok[i]), b.GloF[i*GloNF:(i+1)*GloNF], b.GloI[i*GloNI:(i+1)*GloNI], b.OptI[i*O*OptNI:(i+1)*O*OptNI],
		b.OptF[i*O*OptNF:(i+1)*O*OptNF], nopt, b.DeckI[i*DeckK:(i+1)*DeckK], b.DeckN[i*DeckK:(i+1)*DeckK],
		lg[:nopt])
}

// lookShift writes logits(o) * inv + V(o) / tau into out (the look-ahead player's sampling scores).
func lookShift(out []float32, logits []float32, inv float64, v []float64, tau float64) []float32 {
	out = out[:len(logits)]
	for j, x := range logits {
		out[j] = float32(float64(x)*inv + v[j]/tau)
	}
	return out
}

// lookRaw: the look-ahead player's raw move for seat z at sl's decision, given the network's logits in encoded order
// (ent from z.ev.ask). The slot's row inputs are overwritten; the caller's next ask re-encodes.
func (z *modelSeat) lookRaw(sl *slot, logits []float32, tau float64) int {
	e := sl.e
	t0 := time.Now()
	if z.look == nil {
		z.look = e.newLookScratch(z.ev.model)
	}
	ls := z.look
	ls.resetCache() // exp 251: a raw look's cache lives for this decision
	n := len(logits)
	ls.acts = ls.acts[:0]
	for j := 0; j < n; j++ {
		ls.acts = append(ls.acts, sl.d.Options[sl.optMap[j]])
	}
	K := e.cfg.LookK
	if K <= 0 {
		K = 4
	}
	seed := splitmix(sl.gameSeed ^ uint64(sl.steps+1)*0xD1B54A32D192ED03 ^ 0x6c6f6f6b323032)
	ls.setExt(false, 0) // exp 247: lookRaw predates the extension (lookMove is the raw look)
	v := e.lookValues(ls, sl, z.ev.i, &sl.s, &sl.d, ls.acts, e.gonets[z.ev.model], K, seed, &sl.sst)
	shifted := lookShift(make([]float32, n), logits, 1, v, tau)
	sl.sst.LookDec++
	sl.sst.LookNanos += time.Since(t0).Nanoseconds()
	return policyIndex(shifted, sl.e.cfg.Greedy, sl)
}

// lookImagined: the look-ahead player's sample at play-out row r (its decision encoded, logits lg in encoded order),
// with play-out temperature inverse inv; the row's random stream supplies the sample, the worlds come from a seed
// drawn off it.
func (po *playout) lookImagined(w *poWorker, r *poRow, lg []float32, inv float64) int {
	e := po.e
	if w.look == nil {
		w.look = e.newLookScratch(po.ev.model)
		w.look.c310 = po.look310
	}
	ls := w.look
	n := len(lg)
	ls.acts = ls.acts[:0]
	for j := 0; j < n; j++ {
		ls.acts = append(ls.acts, r.sl.d.Options[r.sl.optMap[j]])
	}
	K := e.cfg.PlayoutLookK
	if K <= 0 {
		K = 1
	}
	net := po.pnet
	if net == nil {
		net = e.gonets[po.ev.model]
	}
	// lg aliases the row's logits in the search buffers; lookValues only writes the row's inputs, so copy first anyway
	base := append([]float32(nil), lg...)
	seed := splitmix(r.rng ^ 0x6c6f6f6b494d47)
	ls.setExt(e.lookExtWanted(po.ev.model, &r.sl.d, base, inv), r.sl.d.Kind) // exp 247
	v := e.lookValues(ls, po.root, r.row, &r.sl.s, &r.sl.d, ls.acts, net, K, seed, &w.st)
	sc := lookShift(make([]float32, n), base, inv, v, po.lookTau)
	w.st.LookDec++
	if g := e.cfg.PlayoutLookGreedy; int(po.ev.model) < len(g) && g[po.ev.model] { // exp 238
		best := 0
		for k := 1; k < n; k++ {
			if sc[k] > sc[best] {
				best = k
			}
		}
		return best
	}
	m := sc[0]
	for _, x := range sc[1:] {
		m = max(m, x)
	}
	var sum float64
	for _, x := range sc {
		sum += math.Exp(float64(x - m))
	}
	u := float64(r.rng>>11) / (1 << 53) * sum
	for k, x := range sc {
		if u -= math.Exp(float64(x - m)); u < 0 {
			return k
		}
	}
	return n - 1
}
