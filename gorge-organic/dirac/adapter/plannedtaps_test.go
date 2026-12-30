package adapter

import (
	"path/filepath"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// TestPlannedTaps: every offered cast names the lands its payment will tap, which the page lights up as the card is pointed at, and
// casting it taps those. Seat 0 pays by Config.KeepBest's rule, seat 1 by the plain one.
func TestPlannedTaps(t *testing.T) {
	reg := testutil.CorpusRegistry(t)
	e, err := New([]string{"fdn"}, reg, dirac.SurfacePlay)
	if err != nil {
		t.Skip(err)
	}
	fs, _ := filepath.Glob(filepath.Join("..", "testdata", "bench", "fdn", "*.json"))
	casts, same := 0, 0
	for seed := 1; seed <= 12; seed++ {
		var decks [][]*cards.Card
		for _, i := range []int{seed, 3*seed + 1} {
			_, d, err := deck.Load(reg, fs[i%len(fs)])
			if err != nil {
				t.Fatal(err)
			}
			decks = append(decks, d)
		}
		gm, err := e.New(game.Config{Seed: uint64(seed), Names: []string{"p0", "p1"}, Decks: decks, Mulligans: 1, KeepBest: 1})
		if err != nil {
			t.Fatal(err)
		}
		g := gm.(*Game)
		tapped := func() (out []state.ObjID) {
			for p := range g.Board().Players {
				for _, id := range g.Board().Zone(state.ZBattlefield, state.PlayerID(p)) {
					if g.Board().Obj(id).Tapped {
						out = append(out, id)
					}
				}
			}
			return out
		}
		for i := 0; i < 600 && g.Pending() != nil; i++ {
			g.EnsureTaps()
			d := g.Pending()
			for _, a := range d.PaymentActions {
				if len(a.Taps) == 0 {
					t.Fatalf("seed %d: %s names no land to tap", seed, a.Label)
				}
			}
			if len(d.PaymentActions) == 0 {
				repairFirst(t, g)
				continue
			}
			a := d.PaymentActions[i%len(d.PaymentActions)]
			before := tapped()
			if err := g.Submit(decision.Intent{Seq: d.Seq, Player: d.Player, Payment: &decision.PaymentSelection{ActionID: a.ID, Plan: a.Plans[0]}}); err != nil {
				t.Fatal(err)
			}
			for n := 0; n < 20 && g.Pending() != nil && g.Pending().Kind != decision.KPriority; n++ { // targets and modes
				repairFirst(t, g)
			}
			want := slices.Clone(a.Taps)
			got := slices.DeleteFunc(tapped(), func(id state.ObjID) bool { return slices.Contains(before, id) })
			slices.Sort(want)
			slices.Sort(got)
			casts++
			if slices.Equal(got, want) {
				same++
			} else {
				t.Logf("seed %d: %s: named %v, tapped %v", seed, a.Label, want, got)
			}
		}
	}
	if casts < 50 || same*100 < casts*97 {
		t.Errorf("%d of %d casts tapped what they named", same, casts)
	}
}

// repairFirst answers the pending decision with its first options that go together.
func repairFirst(t testing.TB, g *Game) {
	t.Helper()
	d := g.Pending()
	var err error
	for try := 0; try <= max(d.Min, d.Max)*len(d.Options); try++ { // some asks are finished only by more than Min, or from another start
		want, from := d.Min+try/max(1, len(d.Options)), try%max(1, len(d.Options))
		in := decision.Intent{Seq: d.Seq, Player: d.Player, Choices: []int{}}
		for n := 0; n < len(d.Options) && len(in.Choices) < want; n++ {
			in.Choices = append(in.Choices, (from+n)%len(d.Options))
			if len(in.Choices) == want && d.Validate(in) != nil {
				in.Choices = in.Choices[:len(in.Choices)-1]
			}
		}
		if err = g.Submit(in); err == nil {
			return
		}
	}
	t.Fatal(err)
}
