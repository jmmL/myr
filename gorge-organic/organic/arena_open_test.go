package organic

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
)

// TestArenaOpenNet (exp 192): the arena loads a learned opening model (and bottoming model) for its seat, model id 0,
// so the bundle's mulligans can be checked by hand; a bottoming model alone is refused, as in Config.
func TestArenaOpenNet(t *testing.T) {
	deck := sampleDecks(t, 1)[0]
	p := writeOpenNet(t, 0.5)
	ar, err := NewArena(ArenaConfig{Deck: deck, OpenNet: p}, nil)
	if err != nil {
		t.Fatal(err)
	}
	if len(ar.e.opennets) != 1 || ar.e.opennets[0] == nil || len(ar.e.bottomnets) != 0 {
		t.Fatalf("opennets %d bottomnets %d", len(ar.e.opennets), len(ar.e.bottomnets))
	}
	if _, err := NewArena(ArenaConfig{Deck: deck, BottomNet: p}, nil); err == nil {
		t.Fatal("BottomNet without OpenNet accepted")
	}
	plain, err := NewArena(ArenaConfig{Deck: deck}, nil)
	if err != nil {
		t.Fatal(err)
	}
	if len(plain.e.opennets) != 0 {
		t.Fatal("opening model loaded without OpenNet")
	}
}

// TestArenaWithoutClosedList: a bot with play-outs at a table without its closed list's cards plays its network alone. Its
// play-outs used to run all the same, and dealt the opponent's real cards.
func TestArenaWithoutClosedList(t *testing.T) {
	look202Skip(t)
	ar, err := NewArena(ArenaConfig{Deck: sampleDecks(t, 1)[0], Belief: 400, BeliefPool: look202Pool, GoNet: look202Net, Playout: 8}, zeroEval{})
	if err != nil {
		t.Fatal(err)
	}
	d := ar.e.belief[0]
	tbl, ids, err := ar.e.set.MatchupN([][]cardset.Entry{d, d})
	if err != nil {
		t.Fatal(err)
	}
	dirac.Register(tbl)
	defer dirac.ReleaseTable(tbl)
	g, err := ar.NewGame(tbl, 1, 7)
	if err != nil {
		t.Fatal(err)
	}
	if g.Searched || g.Sims != 0 {
		t.Fatalf("searched %v, sims %d without a closed list", g.Searched, g.Sims)
	}
	var s dirac.State
	var k dirac.Decision
	s.InitN(tbl, [dirac.MaxSeats][]dirac.CardID{ids[0], ids[1]}, 2, 7, dirac.PlayConfig())
	for range 200 {
		if s.StepInto(&k); k.Kind == dirac.DkNone {
			break
		}
		a, err := g.Pick(&s, &k)
		if err != nil {
			t.Fatal(err)
		}
		s.Apply(a)
	}
	if n := g.Stats().Searches; n != 0 {
		t.Errorf("%d moves searched", n)
	}
}
