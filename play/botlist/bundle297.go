//go:build exp297

package botlist

import "github.com/adams-shaun/gorge/organic"

// bundle297 adds exp 297's bundle of search improvements, as a10 played them in its deciding match
// (experiments/data/297-plan.json; bundle297_test.go compares the two).
func bundle297(c *organic.ArenaConfig) error {
	// 247's look: an imagined move is judged after its combat (at most 4 more moves), stack item or likely reply
	c.LookExt, c.LookExtCombatCap = true, 4
	c.LookExtRule = map[string]float64{"priority": 0.95, "attackers": 0.95, "blockers": 0.95, "target": 0.95,
		"modes": 0, "choose": 0.95, "trig-order": 0}
	c.UnbiasedDeal = true         // 249: the opponent's hidden cards are dealt evenly
	c.DropZ, c.MaxAsks = 2, 10000 // 310: beaten options are dropped, and a search stops growing after 10,000 network asks
	c.CacheKey128 = true          // 310: speed only
	return nil
}
