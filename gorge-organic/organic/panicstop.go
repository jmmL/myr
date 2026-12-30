package organic

// Panic stop (exp 245, from the 20 Dec review): an engine panic inside a game is recovered (exp 227 stepSafe, exp
// 234 recoverSlot) and the game ends as truncated, so a rare rules-kernel bug cannot kill hours of training. A run
// where such games are common is broken, though: its results lean on the games that happened not to hit the bug. So
// once more than 0.2% of the games this process has finished ended in a recovered panic (and at least 3 did), every
// later step fails with an error naming the counts; Python's env.py raises it and the job stops. 234 saw 17 in
// 154,000 games (0.011%): at that rate the stop fires in about 1 run in 1,500. The counts are per process, over all
// its Envs, since matches build a new Env per chunk of pairs.

import (
	"fmt"
	"sync/atomic"
)

var gamesEnded, panicGames atomic.Int64

// notePanicGame counts a game that ended in a recovered engine panic (it never reaches finish).
func notePanicGame() {
	gamesEnded.Add(1)
	panicGames.Add(1)
}

// PanicCounts is the process's finished games and, of them, games ended by a recovered engine panic.
func PanicCounts() (games, panics int64) { return gamesEnded.Load(), panicGames.Load() }

// panicStopLimits is e's stop share and minimum panic count (Config.PanicStopFrac / PanicStopCount; frac < 0: off).
func (e *Env) panicStopLimits() (float64, int64) {
	frac, n := e.cfg.PanicStopFrac, int64(e.cfg.PanicStopCount)
	if frac == 0 {
		frac = 0.002
	}
	if n <= 0 {
		n = 3
	}
	return frac, n
}

// panicStop is the error a step returns once the process's panic share is over e's limit (nil below it or off).
func (e *Env) panicStop() error {
	frac, minN := e.panicStopLimits()
	if frac < 0 {
		return nil
	}
	games, panics := PanicCounts()
	if panics < minN || float64(panics) <= frac*float64(games) {
		return nil
	}
	return fmt.Errorf("organic: panic stop: %d of %d games in this process ended in a recovered engine panic (%.3f%% > %.3f%%, Config.panic_stop_frac; PANIC_REPLAY lines on stderr hold the replays)",
		panics, games, 100*float64(panics)/float64(max(games, 1)), 100*frac)
}
