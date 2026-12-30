package gorged

import (
	"fmt"
	"path/filepath"

	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/server/host"
)

// Both decks of a two-seat dirac game come from one card set, and it is the bot's (bots.Info.CardSet), whose search knows that set
// alone. The page's New game names the bot and no decks; dealt from the decks of every set, it sat the MH3 bot down with
// Foundations decks, or one deck of each.

// deckCardSets is the set of -dirac-sets each deck of pool plays on: the first that holds it.
func deckCardSets(e *adapter.Engine, reg *cards.Registry, dir string, pool []string) (map[string]string, error) {
	out := make(map[string]string, len(pool))
	for _, id := range pool {
		_, d, err := deck.Load(reg, filepath.Join(dir, id+".json"))
		if err != nil {
			return nil, err
		}
		out[id] = e.DeckSupport(d).Set
	}
	return out, nil
}

// oneSetPool is the decks of pool a game may be dealt from: those of the named decks' set, else of the bot's, else of deck
// sameAs's (the last game's), else of one deck drawn by seed. It refuses two named decks of different sets, a bot that does not play the named decks' set, and a bot whose set
// has no deck here. named holds a deck id for each seat, "" for one the server draws. pool is returned as it is where no deck's
// set is known (another engine).
func (c config) oneSetPool(pool []string, seed uint64, policy, botSet, sameAs string, named ...string) ([]string, error) {
	if len(c.deckSets) == 0 {
		return pool, nil
	}
	set, first := "", ""
	for _, id := range named {
		s := c.deckSets[id]
		if s == "" {
			continue
		}
		if set != "" && s != set {
			return nil, fmt.Errorf("decks %q and %q are from different card sets (%s and %s): pick two of one set", first, id, set, s)
		}
		set, first = s, id
	}
	if botSet != "" {
		if set != "" && set != botSet {
			return nil, fmt.Errorf("bot %q plays only decks of card set %s, and deck %q is from %s: pick a deck of its set, or another bot", policy, botSet, first, set)
		}
		set = botSet
	}
	if set == "" {
		set = c.deckSets[sameAs]
	}
	if set == "" {
		set = c.deckSets[host.SeededShuffle(seed, pool)[0]]
	}
	var own []string
	for _, id := range pool {
		if c.deckSets[id] == set {
			own = append(own, id)
		}
	}
	if len(own) == 0 {
		return nil, fmt.Errorf("bot %q plays only decks of card set %s, and this server has none", policy, set)
	}
	return own, nil
}
