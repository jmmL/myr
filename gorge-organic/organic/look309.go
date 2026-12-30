package organic

// Exp 309: look ahead only at unsure choices inside imagined games, per searching model (myr
// experiments/2026-12-23_309_unsure-look.md).
//
// The look-ahead player that plays a search's imagined games (look202.go, extended by look247.go) scores every option
// of every choice. Config.PlayoutLookUnsure[m] is a rule in LookRule's form (decision kind -> threshold; "*" any other
// kind): when model m searches, a choice in its imagined games gets the look only if the network's top move has a
// probability (at the play-out temperature) below its kind's threshold (0: never, above 1: always, a kind not named and
// no "*": always). Any other choice is sampled from the network's odds, with the draw a search without the look would
// use. An empty rule, or none for m, looks everywhere, unless PlayoutLookRule is on. Stats.LookSkip counts the choices
// skipped.
//
// The rule reads only the network's odds for the seat to move, from that seat's view of the imagined world. The older
// PlayoutLookRule applies LookRule, the raw looks' rule, to both models' imagined games; the two can't be combined.

import (
	"errors"
	"fmt"

	"github.com/adams-shaun/gorge/dirac"
)

func checkLookUnsure(cfg *Config) error {
	for m, r := range cfg.PlayoutLookUnsure {
		if len(r) == 0 {
			continue
		}
		if err := checkLookRule(r); err != nil {
			return fmt.Errorf("playout_look_unsure for model %d, checked as a look_rule: %w", m, err)
		}
		if m >= len(cfg.PlayoutLookTau) || cfg.PlayoutLookTau[m] <= 0 {
			return errors.New("organic: playout_look_unsure needs that model's playout_look_tau")
		}
		if cfg.PlayoutLookRule {
			return errors.New("organic: set playout_look_unsure or playout_look_rule, not both")
		}
	}
	return nil
}

// playoutLookWanted: does the imagined choice d of a search by model m get the look, given the network's logits lg
// (temperature inverse inv)?
func (e *Env) playoutLookWanted(m int32, d *dirac.Decision, lg []float32, inv float64) bool {
	if int(m) < len(e.cfg.PlayoutLookUnsure) && len(e.cfg.PlayoutLookUnsure[m]) > 0 {
		return ruleWants(e.cfg.PlayoutLookUnsure[m], d.Kind, lg, inv)
	}
	return !e.cfg.PlayoutLookRule || e.lookWanted(d, lg, inv)
}
