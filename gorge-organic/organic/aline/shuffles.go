package aline

import (
	"cmp"
	"math/rand/v2"
	"slices"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/engine/decision"
)

// Shuffles are the library shuffles of a played game from some position on, each player's in turn. Another line from the same position repeats
// them: a player's next shuffle leaves the library as that player's next shuffle did in the game.
type Shuffles struct{ seat [dirac.MaxSeats][]shuffled }

type shuffled struct {
	order  []dirac.Obj
	chance rand.PCG // where the game's random numbers stood after it, for a coin or a random discard to come
}

// GameShuffles plays ins on g, which must be a fork at the position they were given in, and notes the shuffles.
func GameShuffles(g *adapter.Game, ins []decision.Intent) (*Shuffles, error) {
	out := &Shuffles{}
	g.OnShuffle = func(s *dirac.State, p uint8) {
		out.seat[p] = append(out.seat[p], shuffled{s.LibraryOrder(p), s.Chance()})
	}
	defer func() { g.OnShuffle = nil }()
	for _, in := range ins {
		if err := g.Submit(in); err != nil {
			return nil, err
		}
	}
	return out, nil
}

// Follow makes the shuffles in g those of the game. Past the game's last shuffle g has its own.
func (w *Shuffles) Follow(g *adapter.Game) {
	var n [dirac.MaxSeats]int
	g.OnShuffle = func(s *dirac.State, p uint8) {
		if n[p] >= len(w.seat[p]) {
			return
		}
		real := w.seat[p][n[p]]
		n[p]++
		s.SetLibraryOrder(p, likeOrder(s.LibraryOrder(p), real.order))
		s.SetChance(real.chance)
	}
}

// likeOrder is lib in the order of real. A card that real does not have stays about as deep as it lies in lib.
func likeOrder(lib, real []dirac.Obj) []dirac.Obj {
	depth := make(map[dirac.Obj]float64, len(lib))
	for i, o := range lib {
		depth[o] = (float64(i) + 0.5) / float64(len(lib))
	}
	for i, o := range real {
		if _, ok := depth[o]; ok {
			depth[o] = (float64(i) + 0.5) / float64(len(real))
		}
	}
	out := slices.Clone(lib)
	slices.SortStableFunc(out, func(a, b dirac.Obj) int { return cmp.Compare(depth[a], depth[b]) })
	return out
}
