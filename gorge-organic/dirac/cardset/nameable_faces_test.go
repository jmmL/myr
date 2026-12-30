package cardset

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestNameableFaces: a two-faced card has a name for each face (CR 201.4b-f),
// a prototype face prints the card's one name, and a split card or a Room, which
// has two names at once, is not spelled by one CardID.
func TestNameableFaces(t *testing.T) {
	two := []kop.CardID{3, 9}
	for _, c := range []struct {
		name string
		card kop.CardDef
		want []kop.CardID
		many bool
	}{
		{"one face", kop.CardDef{}, []kop.CardID{3}, false},
		{"modal double-faced", kop.CardDef{Faces: two, FaceMode: kop.FaceModal}, two, false},
		{"prototype", kop.CardDef{Faces: two, FaceMode: kop.FacePrototype}, []kop.CardID{3}, false},
		{"split", kop.CardDef{Faces: two, FaceMode: kop.FaceSplit}, two, true},
		{"room", kop.CardDef{Faces: two, FaceMode: kop.FaceRoom}, two, true},
	} {
		if got := nameableFaces(&c.card, 3); !slices.Equal(got, c.want) {
			t.Errorf("%s: names %v, want %v", c.name, got, c.want)
		}
		if got := manyNames(&c.card); got != c.many {
			t.Errorf("%s: two names at once %v, want %v", c.name, got, c.many)
		}
	}
}
