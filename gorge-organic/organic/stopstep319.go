package organic

import (
	"errors"
	"math"
)

// Exp 319: worlds per round of the stop rule (exp 126), per model id, so that a match can compare two round sizes; and a
// stricter test before 8 worlds, where the standard error itself rests on a few games.

const stopStep126 = 8

// checkStopStep319: a round size without the stop rule would be ignored in silence, so it is refused. One world is too
// few: a paired difference needs two worlds for its standard error.
func (c *Config) checkStopStep319() error {
	for m, n := range c.PlayoutStopSteps {
		if n < 0 || n == 1 {
			return errors.New("organic: playout_stop_steps must be 0 or at least 2")
		}
		if n > 0 && !c.stops319(m) {
			return errors.New("organic: playout_stop_steps needs that model's play-out search with the stop rule (no halving)")
		}
	}
	for m, z := range c.PlayoutStopEarlyZ {
		if !(z >= 0) || math.IsInf(z, 0) {
			return errors.New("organic: playout_stop_early_z must be >= 0")
		}
		if z > 0 && (!c.stops319(m) || c.stopStep319(int32(m)) >= stopStep126) {
			return errors.New("organic: playout_stop_early_z needs that model's play-out search with the stop rule (no halving) and rounds of fewer than 8 worlds")
		}
	}
	return nil
}

// stops319: model m's play-out search runs the stop rule's rounds.
func (c *Config) stops319(m int) bool {
	return m == 0 && c.Playout > 0 && c.PlayoutStopZ > 0 && !c.PlayoutHalving && !c.PlayoutGumbel ||
		m == 1 && c.OppPlayout > 0 && c.OppPlayoutStopZ > 0 && !c.OppPlayoutHalving
}

// atLeast319 is the standard errors a stop or a drop needs after m worlds, where the rule itself asks for z.
func (po *playout) atLeast319(m int, z float64) float64 {
	if m < stopStep126 {
		return max(z, po.earlyZ)
	}
	return z
}

// stopStep319 is model m's worlds between two tests of the stop rule, and its standard errors to stop before 8 worlds.
func (e *Env) stopStep319(m int32) (step int, earlyZ float64) {
	if int(m) < len(e.cfg.PlayoutStopEarlyZ) {
		earlyZ = e.cfg.PlayoutStopEarlyZ[m]
	}
	return e.cfg.stopStep319(m), earlyZ
}

func (c *Config) stopStep319(m int32) int {
	if int(m) < len(c.PlayoutStopSteps) && c.PlayoutStopSteps[m] > 0 {
		return c.PlayoutStopSteps[m]
	}
	if c.PlayoutStopStep > 0 {
		return c.PlayoutStopStep
	}
	return stopStep126
}
