package organic

import "github.com/adams-shaun/gorge/dirac"

// Stopped games (exp 298). dirac ends a game without a winner when it can't go on: at a card interaction it doesn't play
// (dirac.StallIsUnmodelled) or at one of its fixed limits. Stats.RuleStops and CapStops count such real games apart from
// real draws (Draws still holds all three; the move trace names the reason), PoStalls the play-outs that ended so and
// LookStalls the one-move looks.
//
// An imagined game that stopped scored 0.5, better than any position search rates below that, so a losing searcher could
// steer the real game into a stop. Scoring it 0 would put search off winning moves that sometimes stop. With
// Config.StallSkip a stop says nothing about the move: the play-out has no score of its own and gets the mean of the
// other candidates' finished play-outs in the same dealt world (fillStopped), so it neither gains nor loses there; when
// no candidate finished in that world it is left out for all. A look leaves the option's world out, as for an option not
// legal in it. Off by default (same games as before). A real draw stays 0.5.

// gameStopped reports whether the engine stopped the game at s: over without a winner and not by the rules. StallLoop (an
// endless mandatory loop) is a draw by the rules (CR 104.4b).
func gameStopped(s *dirac.State) bool {
	return s.Stalled() && s.Winner() < 0 && s.StallReason() != dirac.StallLoop
}

// skipStop: an imagined game that ended at s is to be left without a score.
func (e *Env) skipStop(s *dirac.State) bool { return e.cfg.StallSkip && gameStopped(s) }

// noteDraw counts a finished real game without a winner: every one in Draws, a stopped one by its kind as well.
func (st *Stats) noteDraw(s *dirac.State) {
	st.Draws++
	switch {
	case !gameStopped(s):
	case dirac.StallIsUnmodelled(s.StallReason()):
		st.RuleStops++
	default:
		st.CapStops++
	}
}

// fillStopped gives every play-out of the round that stopped (stopped[jb]) the mean score of the finished play-outs of
// its world jobK[jb], and marks it scored; a world with none keeps its stopped play-outs unscored.
func fillStopped(jobK []int32, val []float64, got, stopped []bool) {
	sum, n := map[int32]float64{}, map[int32]int{}
	for jb, ok := range got {
		if ok {
			sum[jobK[jb]] += val[jb]
			n[jobK[jb]]++
		}
	}
	for jb, s := range stopped {
		if k := jobK[jb]; s && n[k] > 0 {
			val[jb], got[jb] = sum[k]/float64(n[k]), true
		}
	}
}
