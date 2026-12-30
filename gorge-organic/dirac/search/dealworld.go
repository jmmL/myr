package search

import "github.com/adams-shaun/gorge/dirac"

// DealWorld re-deals what seat cannot see in s from (a, b) exactly as one of
// Search's simulations does (the seat's own library order; the opponent's hand
// and library from the closed list, the learned beliefs or, under Clairvoyant,
// the real hand with a re-shuffled library), then re-seeds s's chance with b.
// It is for callers that run their own lookahead on the Searcher's belief
// (organic play-out search, exp 060); it touches no tree state.
func (sr *Searcher) DealWorld(s *dirac.State, seat uint8, a, b uint64) {
	sr.seat = seat
	sr.redeal(s, a, b)
}

// RedealSeed is the (a, b) pair Search's simulation sim of a decision with
// seed seed deals its world from.
func RedealSeed(seed uint64, sim int) (uint64, uint64) { return redealSeed(seed, sim) }
