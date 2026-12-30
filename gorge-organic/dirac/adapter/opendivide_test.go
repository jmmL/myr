package adapter

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/engine/state"

	"github.com/adams-shaun/gorge/testkit/testutil"

	"github.com/adams-shaun/gorge/engine/cards"
)

// TestOpenDivisionServed: a 7/7 trampler blocked by four 1/1s has more splits
// than are listed. The attacker's seat is asked when the game's config names it,
// refuses shares that break the rule, deals the shares sent, and the recording
// replays; without the config nothing is asked. AutoTrample, which a match sets
// for its bots, takes none of this from the seat.
func TestOpenDivisionServed(t *testing.T) {
	for _, auto := range []bool{false, true} {
		openDivisionServed(t, auto)
	}
}

func openDivisionServed(t *testing.T, auto bool) {
	reg := testutil.CorpusRegistry(t)
	e, err := New([]string{"fdnblbmh3"}, reg, dirac.SurfacePlay)
	if err != nil {
		t.Skip(err)
	}
	decks := [][]*cards.Card{
		labelDeck(t, reg, map[string]int{"Quilled Greatwurm": 8, "Forest": 32}),
		labelDeck(t, reg, map[string]int{"Llanowar Elves": 24, "Forest": 16}),
	}
	for i := range 60 {
		c := game.Config{Seed: uint64(9100 + i), Names: []string{"p0", "p1"}, Mulligans: 1, Decks: decks, OpenDivide: 1, AutoTrample: auto}
		gm, err := e.New(c)
		if err != nil {
			t.Fatal(err)
		}
		g, done := gm.(*Game), false
		playOutRequired(t, g, c.Seed, func() {
			if !done {
				done = openDivisionAt(t, e, c, g)
			}
		})
		if done {
			return
		}
	}
	t.Fatal("four blockers never met the trampler in 60 random games")
}

func openDivisionAt(t *testing.T, e *Engine, c game.Config, g *Game) bool {
	d := g.Pending()
	if d.Kind != decision.KBlockers {
		return false
	}
	var picks []int
	var used []state.ObjID
	for i, o := range d.Options {
		if len(picks) < 4 && o.Attacker == d.Options[0].Attacker && !slices.Contains(used, o.Obj) {
			picks, used = append(picks, i), append(used, o.Obj)
		}
	}
	if len(picks) < 4 || g.cardName(g.RefOf(d.Options[0].Attacker)) != "Quilled Greatwurm" {
		return false
	}
	fg := g.Fork().(*Game)
	if err := fg.Submit(decision.Intent{Seq: d.Seq, Player: d.Player, Choices: picks}); err != nil {
		return false
	}
	for range 6 {
		fd := fg.Pending()
		if fd == nil || fd.Kind != decision.KPriority {
			break
		}
		pass := slices.IndexFunc(fd.Options, func(o decision.Option) bool { return o.Kind == "pass" })
		if err := fg.Submit(decision.Intent{Seq: fd.Seq, Player: fd.Player, Choices: []int{pass}}); err != nil {
			t.Fatal(err)
		}
	}
	fd := fg.Pending()
	if fd == nil || fd.DamageDivision == nil {
		t.Fatalf("not asked to divide: %+v", fd)
	}
	div := fd.DamageDivision
	if !div.Open || len(fd.Options) != 1 || fd.Player != 0 || !slices.Equal(div.Splits[0], []int{1, 1, 1, 1}) || div.Total != 7 {
		t.Fatalf("division %+v, %d options, player %d", div, len(fd.Options), fd.Player)
	}
	in := decision.Intent{Seq: fd.Seq, Player: 0, Choices: []int{0}}
	for _, bad := range [][]int{{7, 0, 0}, {0, 1, 1, 1}, {1, 1, 1, 5}, {-1, 6, 1, 1}} {
		in.Division = bad
		if fg.Submit(in) == nil {
			t.Fatalf("shares %v were taken", bad)
		}
	}
	auto := fg.Fork().(*Game) // the kernel's own assignment tramples 3 over
	in.Division = nil
	if err := auto.Submit(in); err != nil {
		t.Fatal(err)
	}
	life := auto.Board().Players[1].Life + 3
	in.Division = []int{0, 5, 0, 2}
	if err := fg.Submit(in); err != nil {
		t.Fatal(err)
	}
	for i, id := range used {
		if at := fg.Board().Obj(id).Zone; (at == state.ZGraveyard) != (i == 1 || i == 3) {
			t.Errorf("blocker %d is in zone %v after shares %v", i, at, in.Division)
		}
	}
	if got := fg.Board().Players[1].Life; got != life {
		t.Errorf("life %d, want %d", got, life)
	}
	if _, err := e.ReplayTo(fg.Log(), c, len(fg.Log().Intents)); err != nil {
		t.Errorf("replay: %v", err)
	}
	c.OpenDivide = 0
	if _, err := e.ReplayTo(fg.Log(), c, len(fg.Log().Intents)); err == nil {
		t.Error("a replay without the seat's bit accepted the extra answer")
	}
	return true
}
