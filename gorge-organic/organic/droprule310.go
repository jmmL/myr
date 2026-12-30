package organic

// Exp 310: a play-out search spends its worlds on the candidates that can still win.
//
// The stop rule (exp 126) gives every candidate the same worlds and ends once the leader beats, or about equals, every
// rival. One close rival therefore keeps all of them running to the last world, and the slowest MH3 moves are this
// case: five or more candidates, long imagined games, all 64 worlds. Two rules, both per model id and off by default:
//
//   - PlayoutDropZ: after each round from PlayoutDropFrom worlds on, a candidate the leader beats by more than z standard
//     errors of their paired difference (the stop rule's own test) is dropped: it gets no more worlds and can't be
//     chosen. The leader is never dropped. The candidates that stay see
//     the same worlds and random streams as in the full search, so the move differs only when a dropped candidate would
//     have come back to win, or the search, now able to stop earlier, would have changed its mind. Like the
//     stop rule, it takes a gap that was the same in every world so far as certain. (With StallSkip, an
//     imagined game the engine stopped is scored by the other candidates' games in its world, now fewer.)
//   - PlayoutMaxAsks: a limit on the work of one search, in network asks (imagined moves and looks, cached answers
//     included). It is tested between rounds, so a search goes over by up to one round. Counting asks rather than time
//     keeps games repeatable.

import (
	"errors"
	"math"
)

const dropFrom310 = 16

// checkDropRule310: the rules live inside the stop rule's rounds, so a model that sets one needs the stop rule.
func (c *Config) checkDropRule310() error {
	for m := range max(len(c.PlayoutDropZ), len(c.PlayoutDropFrom), len(c.PlayoutMaxAsks)) {
		var z float64
		var from int
		var asks int64
		if m < len(c.PlayoutDropZ) {
			z = c.PlayoutDropZ[m]
		}
		if m < len(c.PlayoutDropFrom) {
			from = c.PlayoutDropFrom[m]
		}
		if m < len(c.PlayoutMaxAsks) {
			asks = c.PlayoutMaxAsks[m]
		}
		if !(z >= 0) || math.IsInf(z, 0) || from < 0 || asks < 0 {
			return errors.New("organic: playout_drop_z, playout_drop_from and playout_max_asks must be >= 0")
		}
		if z == 0 && asks == 0 {
			continue
		}
		stop := m == 0 && c.Playout > 0 && c.PlayoutStopZ > 0 && !c.PlayoutHalving && !c.PlayoutGumbel ||
			m == 1 && c.OppPlayout > 0 && c.OppPlayoutStopZ > 0 && !c.OppPlayoutHalving
		if !stop || m >= len(c.GoNet) || c.GoNet[m] == "" {
			return errors.New("organic: playout_drop_z and playout_max_asks need that model's play-out search with the stop rule (no halving) and go_net")
		}
		// a second stage and recorded targets read every candidate with imagined games, dropped or not
		if z > 0 && (c.Record || m < len(c.PoStage2) && c.PoStage2[m]) {
			return errors.New("organic: playout_drop_z does not work with record or po_stage2")
		}
	}
	return nil
}

// dropRule310 is model m's PlayoutDropZ, PlayoutDropFrom and PlayoutMaxAsks (0: off).
func (e *Env) dropRule310(m int32) (z float64, from int, asks int64) {
	c := &e.cfg
	from = dropFrom310
	if int(m) < len(c.PlayoutDropZ) {
		z = c.PlayoutDropZ[m]
	}
	if int(m) < len(c.PlayoutDropFrom) && c.PlayoutDropFrom[m] > 0 {
		from = c.PlayoutDropFrom[m]
	}
	if int(m) < len(c.PlayoutMaxAsks) {
		asks = c.PlayoutMaxAsks[m]
	}
	return z, from, asks
}

// leader310 is the candidate with the best choice score among those with imagined games and not dropped (-1: none).
func (po *playout) leader310(C int, score func(int) float64) int {
	L := -1
	for c := 0; c < C; c++ {
		if po.qn[c] > 0 && !po.dropped[c] && (L < 0 || score(c) > score(L)) {
			L = c
		}
	}
	return L
}

// drop310 marks the candidates the leader has beaten after m worlds and returns alive without them.
func (po *playout) drop310(alive []int, m, C int, tau, z float64, score func(int) float64) []int {
	L := po.leader310(C, score)
	if L < 0 {
		return alive
	}
	scale := 1.0
	if tau > 0 {
		scale = 1 / tau
	}
	keep := alive[:0]
	for _, r := range alive {
		if r != L && po.qn[r] > 0 {
			if n, _, se := po.paired(m, C, L, r, scale); n >= 2 && score(L)-score(r) > z*se {
				po.dropped[r] = true
				continue
			}
		}
		keep = append(keep, r)
	}
	return keep
}

// asks310: the network asks of the running search so far, imagined moves and looks.
func (po *playout) asks310() int64 {
	var n int64
	for _, w := range po.workers {
		n += w.st.GoEvals + w.st.LookEvals + w.st.Ext247Greedy // the last: moves inside 247's extended looks
	}
	return n
}
