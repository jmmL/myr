package dirac

import (
	"math/rand/v2"
	"sync"
	"sync/atomic"
)

// shuffleHooks are the positions whose library shuffles someone follows (HookShuffles). They are kept by position, outside State, so that a State
// stays free of pointers and its copies are not followed; with none, a shuffle pays one atomic load.
var shuffleHooks hooks

type hooks struct {
	n atomic.Int32
	m sync.Map // *State to func(uint8)
}

func (h *hooks) after(s *State, p uint8) {
	if f, ok := h.m.Load(s); ok {
		f.(func(uint8))(p)
	}
}

// HookShuffles calls f after each shuffle of a player's library in s itself, until stop is called. f may put the library in another order
// (SetLibraryOrder). One f a position.
func (s *State) HookShuffles(f func(p uint8)) (stop func()) {
	shuffleHooks.m.Store(s, f)
	shuffleHooks.n.Add(1)
	return func() {
		shuffleHooks.m.Delete(s)
		shuffleHooks.n.Add(-1)
	}
}

// LibraryOrder is p's library, top card first.
func (s *State) LibraryOrder(p uint8) []Obj {
	pl := &s.pl[p]
	return append([]Obj(nil), pl.lib[pl.libLo:pl.libHi]...)
}

// SetLibraryOrder puts p's library in the order given, which must hold the same cards.
func (s *State) SetLibraryOrder(p uint8, order []Obj) {
	pl := &s.pl[p]
	l := pl.lib[pl.libLo:pl.libHi]
	if len(order) != len(l) {
		panic("kernel: another library's order")
	}
	var in [MaxObj]bool
	for _, o := range l {
		in[o] = true
	}
	for _, o := range order {
		if !in[o] {
			panic("kernel: another library's order")
		}
		in[o] = false
	}
	copy(l, order)
}

// Chance is where s's random numbers stand; SetChance puts them there.
func (s *State) Chance() rand.PCG { return s.rng.pcg }

// SetChance is Chance's other half.
func (s *State) SetChance(c rand.PCG) { s.rng.pcg = c }
