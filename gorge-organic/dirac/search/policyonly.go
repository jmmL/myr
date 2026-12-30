package search

import "github.com/adams-shaun/gorge/dirac"

// Local addition (mtg-rl exploit, not upstream): Options.PolicyOnly, a seat
// that plays its network's policy with no tree search, for a policy-gradient
// learner. Search builds the root point exactly as it would for a search (the
// bot's answer first, the network's candidate priors softmaxed over the kept
// candidates) and then, instead of running simulations, draws one candidate
// from the prior with a stream seeded by the decision's seed (the same seed a
// search would use, so a game replays exactly). PolicyGreedy plays the
// argmax (ties to the lower index) instead.
//
// The Result has Prior = the behaviour policy, Choice = the draw, one visit
// on the choice (so a record's policy mask holds), Q 0 and RootValue 0.5
// (no search value exists; the recorder writes the network's own value).

// policyOnly finishes Search under PolicyOnly. Allocation-free.
func (sr *Searcher) policyOnly(res *Result, pt *point) *Result {
	best := 0
	if sr.Opts.PolicyGreedy {
		for i := 1; i < pt.n; i++ {
			if pt.prior[i] > pt.prior[best] {
				best = i
			}
		}
	} else {
		u := float64(splitmix(sr.seed^sr.Opts.ChoiceSalt^0x706f6c6963792d6f)>>11) / (1 << 53)
		best = pt.n - 1
		acc := 0.0
		for i := 0; i < pt.n; i++ {
			acc += pt.prior[i]
			if u < acc {
				best = i
				break
			}
		}
	}
	res.Visits[best] = 1
	res.RootValue = 0.5
	res.VisitBest = best
	res.Choice = best
	res.NActs = 0
	for j := pt.off[best]; j < pt.off[best+1]; j++ {
		res.Acts[res.NActs] = dirac.Action(pt.acts[j])
		res.NActs++
	}
	res.Stats = sr.St
	return res
}
