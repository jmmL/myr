package adapter

import (
	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/engine/cards"
)

// Kernel access for a seat that plays the kernel's own steps (an a-line bot, organic/arena.go): it walks an answer
// pick by pick with Picks, reads each step's position with PickPosition, and submits the folded answer as any seat
// does, so the log, undo and replay see an ordinary intent.

// ExtraDecks are decks whose cards every two-seat game's table also holds, read by New: a closed list of decks a
// seat's search deals the opponent's hidden cards from needs those cards in the game's table. The game itself plays
// only its own two decks. A table the extra cards' matchup guards refuse is built without them.
var ExtraDecks [][]cardset.Entry

// ExtraDecksBySet, when it has an entry for the set a game is tried on, replaces ExtraDecks there: an arena serving
// several card sets (FDN and MH3) keeps each set's closed list in that set's tables only, so an FDN game's table is
// not refused for holding MH3 cards, and an MH3 game's table holds the MH3 closed list.
var ExtraDecksBySet map[string][][]cardset.Entry

// CompatibleDecks is the part of extra whose cards s's matchup guards accept in one table beside base (the two game
// decks, or none): extra in order, a chunk kept whole when the table with it passes, else split in halves down to
// single decks. MH3's closed list holds card pairs the guards refuse together (a granted convoke or improvise beside
// an emerge card), so its whole union is refused; this is the largest-first subset an arena's search can deal from.
func CompatibleDecks(s cardset.Set, base, extra [][]cardset.Entry) [][]cardset.Entry {
	kept := append([][]cardset.Entry{}, base...)
	var add func(c [][]cardset.Entry)
	add = func(c [][]cardset.Entry) {
		if len(c) == 0 {
			return
		}
		if _, _, err := s.MatchupN(append(kept[:len(kept):len(kept)], c...)); err == nil {
			kept = append(kept, c...)
			return
		}
		if len(c) > 1 {
			add(c[:len(c)/2])
			add(c[len(c)/2:])
		}
	}
	for i := 0; i < len(extra); i += 256 {
		add(extra[i:min(i+256, len(extra))])
	}
	return kept[len(base):]
}

// FitExtra is the part of extra (a closed list whose cards already share one table) that fits beside base, the game's
// two decks, found fast: each distinct card of extra is tried alone beside base, decks holding a card the guards
// refuse there are dropped, and the rest is checked whole (CompatibleDecks only if that still fails). A few hundred
// small tables, well under a second, where CompatibleDecks over thousands of decks takes minutes.
func FitExtra(s cardset.Set, base, extra [][]cardset.Entry) [][]cardset.Entry {
	with := func(more ...[]cardset.Entry) error {
		_, _, err := s.MatchupN(append(base[:len(base):len(base)], more...))
		return err
	}
	if with(extra...) == nil {
		return extra
	}
	bad, seen := map[string]bool{}, map[string]bool{}
	for _, d := range base {
		for _, en := range d {
			seen[en.Name] = true
		}
	}
	for _, d := range extra {
		for _, en := range d {
			if !seen[en.Name] {
				seen[en.Name] = true
				bad[en.Name] = with([]cardset.Entry{{Name: en.Name, Count: 1}}) != nil
			}
		}
	}
	var out [][]cardset.Entry
next:
	for _, d := range extra {
		for _, en := range d {
			if bad[en.Name] {
				continue next
			}
		}
		out = append(out, d)
	}
	if len(out) == 0 || with(out...) == nil {
		return out
	}
	return CompatibleDecks(s, base, out)
}

// matchupExtra builds s's table for two decks and the extra decks' cards.
func matchupExtra(s cardset.Set, decks [][]*cards.Card, extra [][]cardset.Entry) (*kop.Table, error) {
	es := [][]cardset.Entry{entries(s, decks[0]), entries(s, decks[1])}
	es = append(es, extra...)
	tbl, _, err := s.MatchupN(es)
	return tbl, err
}

// PickPosition is the scratch position and kernel step the last Picks call stopped at (the pending step when it was
// handed no picks). It is the whole position, hidden cards included: a seat reads only its own player's view of it.
// Valid until the next call on g.
func (g *Game) PickPosition() (*dirac.State, *dirac.Decision) { return g.ws, &g.wd }
