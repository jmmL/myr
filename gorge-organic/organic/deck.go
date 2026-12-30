package organic

// deck.go (exp 099): the deciding seat's own deck list as a model input.
//
// Each row gets the unordered list of the deciding seat's starting deck: up to DeckK distinct cards as pool card + 1
// (Buffers.DeckI, 0 = empty) with their copy counts (Buffers.DeckN). Only the deciding seat's own list is ever
// written, never the opponent's:
//   - in the real game, the seat's registered list (the matchup's deck, or the arena seat's SetOwnDeck list, else
//     the cards it owns in the game);
//   - in a search world, for the searching seat, the same list (a world re-shuffles its library, never changes it);
//   - in a search world, for the imagined opponent, the list that world's deal implies: the cards the searching seat
//     has seen plus the ones the closed-list deal gave its hand and library (dirac State.OwnedCards). The closed list
//     picks a deck whose colours cover the opponent's seen colours, so this is a plausible deck of those colours,
//     never the real opposing list. When worlds deal the opponent's real hidden cards (no closed list, or
//     PlayoutClairvoyant) the imagined opponent gets no list (all zeros: the model reads "list unknown").
// Models without the deck input (ModelConfig.own_deck false, every model before 099) never read these arrays.

import (
	"errors"
	"slices"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// DeckK is the most distinct cards of a deck list a row carries (FDN limited decks have ~20-25; more are dropped and
// counted in Stats.DeckTrunc).
const DeckK = 64

// deckEntry is one distinct card of a list: its pool card id (0-based) and copies.
type deckEntry struct {
	id int32
	n  int32
}

// deckOf turns a list of table cards into sorted pool entries (cards missing from the pool are dropped).
func deckOf(ids []kop.CardID, poolOf []int32, out []deckEntry) []deckEntry {
	out = out[:0]
	var buf [2 * dirac.MaxDeck]int32
	k := 0
	for _, c := range ids {
		if int(c) < len(poolOf) && poolOf[c] >= 0 && k < len(buf) {
			buf[k] = poolOf[c]
			k++
		}
	}
	p := buf[:k]
	slices.Sort(p)
	for i := 0; i < len(p); {
		j := i
		for j < len(p) && p[j] == p[i] {
			j++
		}
		out = append(out, deckEntry{id: p[i], n: int32(j - i)})
		i = j
	}
	return out
}

// BindDeck replaces the deck input arrays (after Bind; Bind allocates its own when the caller binds none).
func (e *Env) BindDeck(di []int32, dn []float32) error {
	B := e.cfg.Batch
	if len(di) != B*DeckK || len(dn) != B*DeckK {
		return errors.New("organic: deck buffer sizes do not match the config")
	}
	e.b.DeckI, e.b.DeckN = di, dn
	return nil
}

// worldOppDeck reports whether search worlds of sl deal the opponent's hidden cards from a sampled list (the closed
// list), so the imagined opponent may read the list its world implies.
func (e *Env) worldOppDeck(sl *slot) bool {
	return sl.m != nil && sl.m.belief != nil && !e.cfg.PlayoutClairvoyant && !sl.clair
}

// clairvoyant reports whether model m's searches deal the real hidden cards (PlayoutClairvoyant for every seat, or
// PlayoutClairvoyantModels[m] for one: exp 194).
func (e *Env) clairvoyant(m int32) bool {
	cm := e.cfg.PlayoutClairvoyantModels
	return e.cfg.PlayoutClairvoyant || (m >= 0 && int(m) < len(cm) && cm[m])
}

// prepDeck sets sl.rowDeck to the list row encodes for seat me at s (see the file comment). world: s is an imagined
// world of the game (not the game itself); root: the searching seat in it.
func (e *Env) prepDeck(sl *slot, s *dirac.State, me uint8) {
	sl.rowDeck = nil
	if e.cfg.OwnDeckOff {
		return
	}
	world := sl.world || s != &sl.s
	root := sl.d.Player
	if sl.world {
		root = uint8(sl.worldRoot)
	}
	if !world || me == root {
		if sl.m != nil && int(me) < len(sl.m.deck) && sl.m.deck[me] != nil {
			sl.rowDeck = sl.m.deck[me]
			return
		}
	} else if !e.worldOppDeck(sl) {
		return
	}
	var buf [2 * dirac.MaxDeck]dirac.CardID
	n := s.OwnedCards(me, buf[:])
	if sl.m == nil {
		return
	}
	sl.deckScr = deckOf(buf[:n], sl.m.poolOf, sl.deckScr)
	sl.rowDeck = sl.deckScr
}

// writeDeck writes sl.rowDeck into row i.
func (e *Env) writeDeck(sl *slot, i int, st *Stats) {
	b := e.b
	if b.DeckI == nil {
		return
	}
	di := b.DeckI[i*DeckK : (i+1)*DeckK]
	dn := b.DeckN[i*DeckK : (i+1)*DeckK]
	clear(di)
	clear(dn)
	for k, en := range sl.rowDeck {
		if k >= DeckK {
			st.DeckTrunc++
			break
		}
		di[k] = en.id + 1
		dn[k] = float32(en.n)
	}
}

// SetOwnDeck gives the arena seat its registered deck list (cards of the game's table), for hosts whose position does
// not hold every card the seat owns (Spellbench's observed positions). Without it the seat's list is the cards it owns
// in the position it is given.
func (g *ArenaGame) SetOwnDeck(seat uint8, ids []kop.CardID) {
	g.a.mu.Lock()
	defer g.a.mu.Unlock()
	m := g.sl.m // the game's own matchup (Arena.NewGame), shared with its play-out rows
	if int(seat) >= len(m.deck) {
		return
	}
	m.deck[seat] = deckOf(ids, m.poolOf, nil)
}
