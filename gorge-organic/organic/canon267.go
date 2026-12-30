package organic

// Exp 267: one declaration order for multi-creature attacks and blocks (experiments/2026-12-21_267_*.md).
//
// dirac declares attackers one creature at a time (one AkAttack per creature and defender, then AkDone) and blockers one
// (blocker, attacker) pair at a time, so attacking with {A, B, C} can be entered in 3! orders and search's candidates and
// the policy's odds are split across orders that reach the same combat. With Config.CanonCombat set for a model, the
// option list that model sees inside a declaration offers only picks above the largest pick served so far in it
// (dirac State.LastDeclaredPick): attackers in ascending object order, block pairs in ascending (blocker, attacker)
// order. Done and every non-pick option stay. While the engine withholds Done after a pick (a menace attacker with one
// blocker, an attacker that must attack still at home), the whole list is offered: the picks that would complete the
// declaration can all lie below the largest one, which left an empty menu, or only optional picks above it, which
// forced one of them. The engine's rules are unchanged: only the menu the network scores (and search's candidates,
// drawn from it) shrinks, so every legal declaration is still reachable, in exactly one order unless Done was withheld
// on the way (TestCanonicalCombatReachability, TestCanonCombatDoneWithheld). The setting follows the model choosing,
// not the seat: the game slot takes it from the asking model, a play-out's rows and look scratch from their search's
// model.

import (
	"slices"

	"github.com/adams-shaun/gorge/dirac"
)

// canonCombat: whether model m declares combat in one order (Config.CanonCombat).
func (e *Env) canonCombat(m int32) bool {
	return int(m) < len(e.cfg.CanonCombat) && e.cfg.CanonCombat[m]
}

func canonCombatKind(d *dirac.Decision) bool {
	return d.Kind == dirac.DkAttackers || d.Kind == dirac.DkBlockers
}

// canonAllowed appends to out the indices of d's options the canonical order allows at s and returns it: never none
// when d has options, as Done is always kept and a list without Done is kept whole.
func canonAllowed(s *dirac.State, d *dirac.Decision, out []int) []int {
	src, tgt, ok := s.LastDeclaredPick()
	ok = ok && slices.ContainsFunc(d.Options[:d.N], func(a dirac.Action) bool { return a.Kind() == dirac.AkDone })
	for k, a := range d.Options[:d.N] {
		if ok {
			switch a.Kind() {
			case dirac.AkAttack:
				if dirac.Obj(a.Source()) <= src {
					continue
				}
			case dirac.AkBlock:
				b, at := dirac.Obj(a.Source()), dirac.Obj(a.Target())
				if b < src || b == src && at <= tgt {
					continue
				}
			}
		}
		out = append(out, k)
	}
	return out
}
