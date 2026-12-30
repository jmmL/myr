package organic

import (
	"reflect"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/lab"
)

// TestLeanMemTables: an Env under ORGANIC_LEANMEM gives a caller the same card tables, though it doesn't keep them.
func TestLeanMemTables(t *testing.T) {
	defer func(v bool) { leanMem = v }(leanMem)
	decks := sampleDecks(t, 2)
	var got [2][3]any
	for i, on := range []bool{false, true} {
		leanMem = on
		e, err := New(Config{Set: "fdn", Batch: 1, Decks: decks})
		if err != nil {
			t.Fatal(err)
		}
		if on && (e.Cards.CardF != nil || e.CardsX != nil || e.CardCodes != nil) {
			t.Error("the Env kept a card table")
		}
		ct, cx, cc, err := e.CardRows()
		if err != nil {
			t.Fatal(err)
		}
		got[i] = [3]any{ct, cx, cc}
		if on && (e.Cards.N != ct.N || !reflect.DeepEqual(e.Cards.Names, ct.Names)) {
			t.Error("the count or the names differ")
		}
	}
	if !reflect.DeepEqual(got[0], got[1]) {
		t.Error("the card tables differ")
	}
}

// TestLeanMemOpening: the opening code reads card rows in play, so such an Env keeps them.
func TestLeanMemOpening(t *testing.T) {
	for _, c := range []Config{{OpenLog: true}, {OpenNet: []string{"x"}}, {BottomNet: []string{"x"}}, {OpenRule: []string{"x"}},
		{BottomRule: []string{"x"}}, {OpenVecs: true}, {OpenTurns: true}} {
		if !c.readsCardRows() {
			t.Errorf("%+v", c)
		}
	}
	if (&Config{Search: true, Record: true}).readsCardRows() {
		t.Error("plain self-play keeps the tables")
	}
}

func TestInternDeck(t *testing.T) {
	set, err := cardset.ByName("fdn")
	if err != nil {
		t.Skip(err)
	}
	pool, err := set.Pool()
	if err != nil {
		t.Skip(err)
	}
	e := &Env{pool: pool, poolName: map[string]int32{}}
	for i := range pool.Cards {
		if _, dup := e.poolName[pool.Cards[i].Name]; !dup {
			e.poolName[pool.Cards[i].Name] = int32(i)
		}
	}
	d := lab.Deck{Name: "d", Cards: []cardset.Entry{{Name: pool.Cards[3].Name, Count: 2}, {Name: "no such card", Count: 1}}}
	want := lab.Deck{Name: "d", Cards: append([]cardset.Entry(nil), d.Cards...)}
	e.internDeck(&d)
	if !reflect.DeepEqual(d, want) {
		t.Errorf("%+v, not %+v", d, want)
	}
}
