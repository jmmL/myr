package organic

// Exp 269: score imagined games at quiet points, and spend spare time on close finalists
// (experiments/2026-12-21_269_quiet-leaves-finalists.md). Two switches per model id, off by default (bit-identical):
//
//   - Config.PoQuiet: a play-out that reaches its stop point (turn or decision cap) with spells on the stack, or inside
//     combat (a declaration pending, or a creature attacking), plays on until the position is quiet, at most
//     PoQuietExtra (default 12) more of its own decisions past the decision cap; the value head then scores a quiet
//     position, where its read is least noisy. Stats.PoQuietExt counts play-outs that went past their stop point.
//   - Config.PoStage2: after the play-out search, when the top two candidates by choice score are within PoStage2SE
//     (default 1.5) standard errors of their paired difference, or the policy's top probability is under
//     PoStage2PTop (default 0.75) on a combat, target or early-turn (turn <= 4) decision, the top PoStage2Top (3)
//     candidates are searched again on PoStage2K (64) fresh worlds with PoStage2Turns (3)-turn quiet play-outs (20
//     decisions per turn, stop rule off), and the move is the best of those by prior + Q2 / tau. Stats.Po2Dec counts
//     second stages by trigger (close, unsure), Po2Changed the ones that changed the move, Po2Nanos their time.

import (
	"math"
	"sort"
	"time"

	"github.com/adams-shaun/gorge/dirac"
)

func (e *Env) poQuiet(m int32) bool  { return int(m) < len(e.cfg.PoQuiet) && e.cfg.PoQuiet[m] }
func (e *Env) poStage2(m int32) bool { return int(m) < len(e.cfg.PoStage2) && e.cfg.PoStage2[m] }

// quietPos: nothing on the stack and no combat under way (no declaration pending, no creature attacking).
func quietPos(s *dirac.State, d *dirac.Decision) bool {
	return s.StackLen() == 0 && d.Kind != dirac.DkAttackers && d.Kind != dirac.DkBlockers && !s.HasAttacker()
}

func defF(x, d float64) float64 {
	if x <= 0 {
		return d
	}
	return x
}

func defI(x, d int) int {
	if x <= 0 {
		return d
	}
	return x
}

// stage2Trigger reports why the decision gets a second stage (0 none, 1 close finalists, 2 unsure policy).
func (po *playout) stage2Trigger(sl *slot, logits []float32, tau float64, res poResult) int {
	cfg := &po.e.cfg
	C := po.C
	if res.best < 0 || C < 2 {
		return 0
	}
	score := func(c int) float64 {
		q := po.qsum[c] / float64(po.qn[c])
		if tau > 0 {
			return po.prior[c] + q/tau
		}
		return q
	}
	// the runner-up by choice score among candidates with play-outs
	r := -1
	for c := 0; c < C; c++ {
		if c != res.best && po.qn[c] > 0 && (r < 0 || score(c) > score(r)) {
			r = c
		}
	}
	if r >= 0 && len(po.wv) >= C {
		var n, s1, s2 float64
		for k := 0; (k+1)*C <= len(po.wv); k++ {
			a, b := po.wv[k*C+res.best], po.wv[k*C+r]
			if a < 0 || b < 0 {
				continue
			}
			d := a - b
			n++
			s1 += d
			s2 += d * d
		}
		if n >= 2 {
			se := math.Sqrt(max((s2-s1*s1/n)/(n-1), 0) / n)
			scale := 1.0
			if tau > 0 {
				scale = 1 / tau
			}
			if score(res.best)-score(r) <= defF(cfg.PoStage2SE, 1.5)*se*scale {
				return 1
			}
		}
	}
	d := &sl.d
	if res.kind == poCombat || d.Kind == dirac.DkTarget || sl.s.Turn() <= 4 {
		if topProb(logits, 1) < defF(cfg.PoStage2PTop, 0.75) {
			return 2
		}
	}
	return 0
}

// stage2 runs the second stage at sl's decision after the first search chose res.best; returns the move and true, or
// false when it did not run. It leaves the second stage's candidates and scores in po.acts / po.qsum / po.qn.
func (po *playout) stage2(sl *slot, logits []float32, tau float64, res poResult) (dirac.Action, bool) {
	cfg := &po.e.cfg
	why := po.stage2Trigger(sl, logits, tau, res)
	if why == 0 {
		return 0, false
	}
	t0 := time.Now()
	st := &sl.sst
	first := po.acts[res.best]
	// the finalists: the top candidates by first-stage choice score
	cs := make([]int, 0, po.C)
	for c := 0; c < po.C; c++ {
		if po.qn[c] > 0 {
			cs = append(cs, c)
		}
	}
	sc := func(c int) float64 {
		q := po.qsum[c] / float64(po.qn[c])
		if tau > 0 {
			return po.prior[c] + q/tau
		}
		return q
	}
	sort.SliceStable(cs, func(a, b int) bool { return sc(cs[a]) > sc(cs[b]) })
	top := defI(cfg.PoStage2Top, 3)
	if len(cs) > top {
		cs = cs[:top]
	}
	keep := map[dirac.Action]bool{}
	for _, c := range cs {
		keep[po.acts[c]] = true
	}
	// a logits copy with every other option out of reach, searched with a cap of len(cs)
	lg := append([]float32(nil), logits...)
	for j := range lg {
		if !keep[sl.d.Options[sl.optMap[j]]] {
			lg[j] = -1e9
		}
	}
	turns := defI(cfg.PoStage2Turns, 3)
	ds, quiet, cap0 := po.ds, po.quiet, po.capOver
	z0, eq0 := po.curStopZ, po.curStopEq
	po.ds = splitmix(ds ^ 0x7374616765320a)
	po.quiet, po.capOver, po.curStopZ, po.curStopEq = true, len(cs), 0, 0
	r2 := po.search(sl, lg, defI(cfg.PoStage2K, 64), turns, 20*turns, tau, false)
	po.ds, po.quiet, po.capOver, po.curStopZ, po.curStopEq = ds, quiet, cap0, z0, eq0
	for _, w := range po.workers { // the second stage's play-outs count with this move's
		st.addPlayout(&w.st)
		w.st = Stats{}
	}
	st.Po2Dec[why-1]++
	st.Po2Nanos += time.Since(t0).Nanoseconds()
	if r2.best < 0 {
		return first, true
	}
	a := po.acts[r2.best]
	if a != first {
		st.Po2Changed++
	}
	return a, true
}
