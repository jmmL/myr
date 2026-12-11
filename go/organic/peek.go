package organic

import (
	"errors"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/search"
)

// peek.go (exp 056, the guesser): training-only targets for a real decision row, kept apart from the view. The
// caller binds PeekBuffers; every real (not search-world) decision row then also gets the opponent's deck index into
// Config.Decks, their real hand, and their cards the decider can see (dirac SeenCards: battlefield, graveyard,
// exile, stack; what the closed list subtracts), as pool card + 1 (0 = empty). Nothing here is read by encodeAt,
// and the model never receives these arrays: they are targets and baselines for an offline guesser only.

const (
	PeekHand = 16 // opponent hand cards per row
	PeekSeen = 64 // opponent seen cards per row
)

// PeekBuffers are the caller's training-target arrays, slot-major.
type PeekBuffers struct {
	OppDeck []int32 // B: the opponent's deck index into Config.Decks
	OppHand []int32 // B*PeekHand
	OppSeen []int32 // B*PeekSeen
}

// BindPeek turns on the training-only targets (after Bind).
func (e *Env) BindPeek(pk *PeekBuffers) error {
	B := e.cfg.Batch
	if len(pk.OppDeck) != B || len(pk.OppHand) != B*PeekHand || len(pk.OppSeen) != B*PeekSeen {
		return errors.New("organic: peek buffer sizes do not match the config")
	}
	e.pk = pk
	return nil
}

// PoolColours writes each pool card's belief colours (search.CardColours: colours, pips, mana produced; bits WUBRG)
// at index pool card + 1, so the caller can rebuild the closed list's deck choice.
func (e *Env) PoolColours(out []int32) error {
	if len(out) < len(e.pool.Cards)+1 {
		return errors.New("organic: pool colours buffer too small")
	}
	out[0] = 0
	for c := range e.pool.Cards {
		out[c+1] = int32(search.CardColours(e.pool, kop.CardID(c)))
	}
	return nil
}

// peek writes row i's targets from the slot's real game (sl.p is the projection encodeAt just made of sl.s).
func (e *Env) peek(sl *slot, i int) {
	pk := e.pk
	me := sl.d.Player
	opp := 1 - me
	pk.OppDeck[i] = int32(sl.key[opp])
	pool := func(c dirac.CardID) int32 {
		if int(c) < len(sl.m.poolOf) && sl.m.poolOf[c] >= 0 {
			return sl.m.poolOf[c] + 1
		}
		return 0
	}
	h := pk.OppHand[i*PeekHand : (i+1)*PeekHand]
	clear(h)
	p := &sl.p
	n := 0
	for o := 0; o < int(p.NObj) && n < PeekHand; o++ {
		po := &p.Objs[o]
		if po.Zone == kop.ZoneHand && po.Owner == opp {
			h[n] = pool(po.Card)
			n++
		}
	}
	sn := pk.OppSeen[i*PeekSeen : (i+1)*PeekSeen]
	clear(sn)
	var buf [PeekSeen]dirac.CardID
	ns := sl.s.SeenCards(opp, me, buf[:])
	for k := 0; k < ns; k++ {
		sn[k] = pool(buf[k])
	}
}
