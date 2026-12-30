//go:build exp310

package botlist

import "github.com/adams-shaun/gorge/organic"

// fast310 switches on exp 310's two speed-ups and exp 279's even split of a search round over the threads.
func fast310(c *organic.ArenaConfig) error {
	c.CacheKey128, c.DropZ, c.FairShare = true, 2, 1
	return nil
}

// asPlayed gives a bot the MH3 matches' search settings (exps 134, 193 and 298).
func asPlayed(c *organic.ArenaConfig) error {
	c.UnbiasedDeal, c.SeenWorlds, c.StallSkip = true, true, true
	return nil
}
