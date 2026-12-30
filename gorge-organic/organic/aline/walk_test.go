package aline

import (
	"context"
	"os"
	"path/filepath"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/engine/view"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// A search for up to two cards is one decision, and which of them goes where is the next. The kernel asks both in a row,
// and the walk must stop at the decision's own two (26 Dec 2026: K2 cast Flare of Cultivation and found nothing).
func TestWalkStopsAtTheDecisionsOwnPicks(t *testing.T) {
	reg := testutil.CorpusRegistry(t)
	e, err := adapter.New([]string{"fdnblbmh3"}, reg, dirac.SurfacePlay)
	if err != nil {
		t.Skip(err)
	}
	file := filepath.Join(t.TempDir(), "d.json")
	if err := os.WriteFile(file, []byte(`{"name":"d","format":"limited","cards":[{"name":"Flare of Cultivation","count":16},{"name":"Forest","count":24}]}`), 0o644); err != nil {
		t.Fatal(err)
	}
	_, d40, err := deck.Load(reg, file)
	if err != nil {
		t.Fatal(err)
	}
	gm, err := e.New(game.Config{Seed: 1, Names: []string{"p0", "p1"}, Decks: [][]*cards.Card{d40, d40}})
	if err != nil {
		t.Fatal(err)
	}
	g := gm.(*adapter.Game)
	first := func(_ *dirac.State, kd *dirac.Decision) (dirac.Action, error) { // a find before done, as long as one is offered
		for _, a := range kd.Options[:kd.N] {
			if a.Kind() != dirac.AkDone {
				return a, nil
			}
		}
		return kd.Options[0], nil
	}
	plain := &Seat{}
	for i := 0; i < 400 && g.Pending() != nil; i++ {
		if pp, ok := gm.(game.PaymentPlanner); ok {
			pp.EnsurePaymentActions()
		}
		d := g.Pending()
		if d.Kind == decision.KChoose && d.Max == 2 && len(d.Options) > 2 && d.Options[0].Kind == "search" {
			in, err := walk(g, d, first)
			if err != nil {
				t.Fatal(err)
			}
			if len(in.Choices) != 2 {
				t.Fatalf("chose %v of up to 2", in.Choices)
			}
			if err := g.Submit(in); err != nil {
				t.Fatal(err)
			}
			next := g.Pending() // which goes onto the battlefield
			if in, err = walk(g, next, first); err != nil {
				t.Fatal(err)
			}
			if err := g.Submit(in); err != nil {
				t.Fatal(err)
			}
			return
		}
		in, ok := decision.Intent{}, false
		if d.Kind == decision.KPriority {
			if len(d.PaymentActions) > 0 {
				pa := d.PaymentActions[0]
				in, ok = decision.Intent{Seq: d.Seq, Player: d.Player, Payment: &decision.PaymentSelection{ActionID: pa.ID, Plan: pa.Plans[0]}}, true
			}
			for j, o := range d.Options {
				if o.Kind == "play_land" || o.Kind == "cast" && !ok {
					in, ok = decision.Intent{Seq: d.Seq, Player: d.Player, Choices: []int{j}}, true
					break
				}
			}
		}
		if !ok {
			if in, err = plain.Decide(context.Background(), view.View{}, *d); err != nil {
				t.Fatal(err)
			}
		}
		if err := g.Submit(in); err != nil {
			t.Fatalf("%s: %v", d.Kind, err)
		}
	}
	t.Fatal("no search for two cards came up")
}
