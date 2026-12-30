package organic

// Exp 248 (experiments/2026-12-20_248_mh3-search-readiness.md): per-set closed lists. Search worlds deal the
// opponent's hidden cards from a closed list of deck lists, colour-matched to what the searcher has seen (exp 099).
// With one list (OppBeliefPool, FDN's training pool) an MH3 game's imagined opponents held FDN decks. With
// OppBeliefPools each set's pool is a closed list of its own, and a matchup deals from the one whose cards cover its
// decks best: the decks' own set.

import (
	"errors"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

// beliefSet is one pool's closed list and the card names its decks use.
type beliefSet struct {
	pool  string
	decks [][]cardset.Entry
	names map[string]bool
}

func (e *Env) loadBeliefSets(cfg Config, set cardset.Set) error {
	if cfg.OppBeliefPool != "" {
		return errors.New("organic: set opp_belief_pools or opp_belief_pool, not both")
	}
	for _, p := range cfg.OppBeliefPools {
		c := cfg
		c.OppBeliefPool = p
		decks, err := beliefDecks(c, set)
		if err != nil {
			return err
		}
		bs := beliefSet{pool: p, decks: decks, names: map[string]bool{}}
		for _, d := range decks {
			for _, en := range d {
				bs.names[en.Name] = true
			}
		}
		e.beliefSets = append(e.beliefSets, bs)
	}
	if len(e.beliefSets) == 0 {
		return errors.New("organic: opp_belief_pools is empty")
	}
	e.belief = e.beliefSets[0].decks
	return nil
}

// beliefPick is the index of the set whose names cover the most cards (copies counted) of the given lists; ties go
// to the earlier set.
func beliefPick(sets []beliefSet, lists ...[]cardset.Entry) int {
	best, bestN := 0, -1
	for k, bs := range sets {
		n := 0
		for _, l := range lists {
			for _, en := range l {
				if bs.names[en.Name] {
					n += en.Count
				}
			}
		}
		if n > bestN {
			best, bestN = k, n
		}
	}
	return best
}

// beliefFor: the closed list a matchup of decks key deals from.
func (e *Env) beliefFor(key [2]int) [][]cardset.Entry {
	if len(e.beliefSets) == 0 {
		return e.belief
	}
	return e.beliefSets[beliefPick(e.beliefSets, e.decks[key[0]].Cards, e.decks[key[1]].Cards)].decks
}
