package dirac

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

// A hook hears its own position's shuffles only, may set the order, and is gone after stop.
func TestHookShuffles(t *testing.T) {
	sc, _ := newBLBScen(t, []cardset.Entry{{Name: "Plains", Count: 9}})
	var other State
	other.CopyFrom(sc.s)
	want := sc.s.LibraryOrder(0)
	slices.Reverse(want)
	var heard []uint8
	stop := sc.s.HookShuffles(func(p uint8) {
		heard = append(heard, p)
		sc.s.SetLibraryOrder(0, want)
	})
	sc.s.shuffleLib(0)
	other.shuffleLib(0)
	if !slices.Equal(heard, []uint8{0}) {
		t.Fatalf("heard %v, want its own one shuffle", heard)
	}
	if got := sc.s.LibraryOrder(0); !slices.Equal(got, want) {
		t.Fatalf("library %v, want the hook's %v", got, want)
	}
	stop()
	sc.s.shuffleLib(0)
	if len(heard) != 1 || shuffleHooks.n.Load() != 0 {
		t.Fatalf("a stopped hook heard %v, %d left", heard, shuffleHooks.n.Load())
	}
}

// Two positions with the same chance shuffle alike.
func TestSetChance(t *testing.T) {
	sc, _ := newBLBScen(t, []cardset.Entry{{Name: "Plains", Count: 9}})
	var other State
	other.CopyFrom(sc.s)
	c := sc.s.Chance()
	sc.s.shuffleLib(0)
	other.shuffleLib(1)
	other.SetChance(c)
	other.shuffleLib(0)
	if got, want := other.LibraryOrder(0), sc.s.LibraryOrder(0); !slices.Equal(got, want) {
		t.Fatalf("%v, want %v", got, want)
	}
}

func TestSetLibraryOrderRefusesOtherCards(t *testing.T) {
	sc, _ := newBLBScen(t, []cardset.Entry{{Name: "Plains", Count: 9}})
	o := sc.s.LibraryOrder(0)
	o[0] = o[1]
	defer func() {
		if recover() == nil {
			t.Fatal("a card twice was taken")
		}
	}()
	sc.s.SetLibraryOrder(0, o)
}
