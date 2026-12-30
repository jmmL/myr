package offerfuzz

import (
	"math/rand/v2"
	"slices"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
)

var basics = []string{"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"}

// pools sorts the card list into what boards are built from.
type pools struct{ all, lands, enablers []string }

// group draws one card mix: the next cards of a shuffled walk of the whole list
// (so every card is dealt), some enablers, some lands and every basic.
func (p *pools) group(r *rand.Rand, walk []string, at *int) []string {
	var out []string
	add := func(n string) {
		if !slices.Contains(out, n) {
			out = append(out, n)
		}
	}
	for range 24 {
		add(walk[*at%len(walk)])
		*at++
	}
	for range 10 {
		if len(p.enablers) > 0 {
			add(p.enablers[r.IntN(len(p.enablers))])
		}
	}
	for range 8 {
		if len(p.lands) > 0 {
			add(p.lands[r.IntN(len(p.lands))])
		}
	}
	for _, b := range basics {
		add(b)
	}
	slices.Sort(out)
	return out
}

// board deals one position over the group's cards.
func board(r *rand.Rand, t *table, seed uint64) (Board, error) {
	b := Board{Cards: t.names, Seed: seed, Cfg: configs[r.IntN(len(configs))]}
	types := func(n string) kop.TypeMask { return t.types[n] }
	var lands, spells []string
	for _, n := range t.names {
		if types(n)&kop.TLand != 0 {
			lands = append(lands, n)
		} else {
			spells = append(spells, n)
		}
	}
	for p := range 2 {
		var deck []string
		// the lands this seat draws on: few kinds, so that a colour often has
		// one source only
		mine := []string{lands[r.IntN(len(lands))], lands[r.IntN(len(lands))], lands[r.IntN(len(lands))], basics[r.IntN(len(basics))]}
		for range 14 + r.IntN(6) {
			deck = append(deck, mine[r.IntN(len(mine))])
		}
		for len(deck) < 48 {
			deck = append(deck, spells[r.IntN(len(spells))])
		}
		es := entries(deck)
		deck = deck[:0]
		for _, e := range es {
			for range e.Count {
				deck = append(deck, e.Name)
			}
		}
		b.Decks[p] = deck
		var li, si []int
		for i, n := range deck {
			if types(n)&kop.TLand != 0 {
				li = append(li, i)
			} else {
				si = append(si, i)
			}
		}
		r.Shuffle(len(li), func(i, j int) { li[i], li[j] = li[j], li[i] })
		r.Shuffle(len(si), func(i, j int) { si[i], si[j] = si[j], si[i] })
		takeN := func(l *[]int, n int) []int {
			n = min(n, len(*l))
			out := (*l)[:n:n]
			*l = (*l)[n:]
			return out
		}
		s := &b.Seats[p]
		s.Battlefield = append([]int{}, takeN(&li, 1+r.IntN(8))...)
		permanent := func(i int) bool { return types(deck[i])&(kop.TInstant|kop.TSorcery) == 0 }
		var auras []int
		for _, i := range takeN(&si, r.IntN(8)) {
			if types(deck[i])&kop.TAura != 0 {
				auras = append(auras, i)
			} else if permanent(i) {
				s.Battlefield = append(s.Battlefield, i)
			} else {
				s.Graveyard = append(s.Graveyard, i)
			}
		}
		s.Graveyard = append(s.Graveyard, takeN(&si, r.IntN(9))...)
		s.Graveyard = append(s.Graveyard, takeN(&li, r.IntN(4))...)
		s.Exile = append([]int{}, takeN(&si, r.IntN(3))...)
		s.Hand = append([]int{}, takeN(&si, 1+r.IntN(5))...)
		s.Hand = append(s.Hand, takeN(&li, r.IntN(3))...)
		for _, i := range s.Battlefield {
			if r.IntN(8) == 0 {
				s.Tapped = append(s.Tapped, i)
			}
			if types(deck[i])&kop.TCreature != 0 && r.IntN(6) == 0 {
				k := kop.CtrP1P1
				if r.IntN(4) == 0 {
					k = kop.CtrM1M1
				}
				s.Counters = append(s.Counters, dirac.StartCounter{Card: i, Kind: k, N: int32(1 + r.IntN(2))})
			}
		}
		var creatures []int
		for _, i := range s.Battlefield {
			if types(deck[i])&kop.TCreature != 0 {
				creatures = append(creatures, i)
			}
		}
		for _, i := range auras {
			if len(creatures) > 0 && r.IntN(2) == 0 {
				s.Attach = append(s.Attach, dirac.StartAttach{Card: i, HostSeat: p, HostCard: creatures[r.IntN(len(creatures))]})
			} else {
				s.Graveyard = append(s.Graveyard, i)
			}
		}
		life := int32([]int{1, 2, 3, 4, 7, 20, 20, 20}[r.IntN(8)])
		s.Life = &life
	}
	return b, nil
}
