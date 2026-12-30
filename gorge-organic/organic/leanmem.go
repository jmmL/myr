package organic

import (
	"os"
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/lab"
)

// Less memory in an Env that only plays, ORGANIC_LEANMEM=1 (off by default). Games, rows and tables are the same.
//
//   - Card tables: Python copies them once, from one probe Env, but every Env kept all of them. With the switch an Env
//     keeps the count and the names, and builds the rest again for a caller that asks (org_cards, org_cards_x,
//     org_card_codes). The opening code reads CardF and the abilities during play, so an Env that uses it keeps those.
//   - A slot's spare game states and a seat's answer cache are made when first used, not all at the start. Raw recorded
//     self-play (ORGANIC_LEANROW) never uses the cache and rarely nests more than a few states.
//   - Decks: every deck of a long list held its own copy of each card name. Now they share the pool's strings.
var leanMem = os.Getenv("ORGANIC_LEANMEM") == "1"

// cardTables builds the pool's card rows with CardsCompat applied.
func (e *Env) cardTables() (*CardTables, error) {
	ct := BuildCardTables(e.pool)
	// CardsCompat may list a chain of smaller pools, smallest first ("fdn,fdnblb" for fdnblbmh3): each keeps its own
	// rows, applied largest first so a smaller pool's rows win (MH3 pipeline).
	if cc := strings.Split(e.cfg.CardsCompat, ","); e.cfg.CardsCompat != "" {
		for k := len(cc) - 1; k >= 0; k-- {
			name := strings.TrimSpace(cc[k])
			if name == "" || name == e.cfg.Set {
				continue
			}
			rs, err := cardset.ByName(name)
			if err != nil {
				return nil, err
			}
			rp, err := rs.Pool()
			if err != nil {
				return nil, err
			}
			if _, err = ct.KeepRows(BuildCardTables(rp)); err != nil {
				return nil, err
			}
		}
	}
	return ct, nil
}

// readsCardRows: the opening code (opening.go) looks card rows up while it plays.
func (c *Config) readsCardRows() bool {
	return c.OpenLog || len(c.OpenNet) > 0 || len(c.BottomNet) > 0 || len(c.OpenRule) > 0 || len(c.BottomRule) > 0 ||
		c.OpenVecs || c.OpenTurns
}

func (e *Env) dropCardTables() {
	e.CardCodes = nil
	if !e.cfg.readsCardRows() {
		e.Cards = &CardTables{N: e.Cards.N, Names: e.Cards.Names}
	}
}

// CardRows gives the three card tables, built again if this Env dropped them.
func (e *Env) CardRows() (*CardTables, *CardTablesX, *CardCodes, error) {
	ct, cx, cc := e.Cards, e.CardsX, e.CardCodes
	var err error
	if ct.CardF == nil {
		if ct, err = e.cardTables(); err != nil {
			return nil, nil, nil, err
		}
	}
	if cx == nil {
		cx = BuildCardTablesX(e.pool)
	}
	if cc == nil {
		if cc, err = BuildCardCodes(e.pool); err != nil {
			return nil, nil, nil, err
		}
	}
	return ct, cx, cc, nil
}

// internDeck lets a deck's card names share the pool's strings and drops the list's spare room.
func (e *Env) internDeck(d *lab.Deck) {
	for i := range d.Cards {
		if c, ok := e.poolName[d.Cards[i].Name]; ok {
			d.Cards[i].Name = e.pool.CardName(kop.CardID(c))
		}
	}
	d.Cards = slices.Clip(d.Cards)
}
