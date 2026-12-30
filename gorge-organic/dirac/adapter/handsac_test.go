package adapter

import (
	"os"
	"path/filepath"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// withSpawn plays to seat 0's first priority with an Eldrazi Spawn (from Malevolent Rumble) on its battlefield, seat 0 having hand
// taps when hand is 1.
func withSpawn(t *testing.T, hand uint8) (*Game, state.ObjID) {
	t.Helper()
	reg := testutil.CorpusRegistry(t)
	e, err := New([]string{"fdnblbmh3"}, reg, dirac.SurfacePlay)
	if err != nil {
		t.Skip(err)
	}
	file := filepath.Join(t.TempDir(), "spawn.json")
	if err := os.WriteFile(file, []byte(`{"name": "spawn", "format": "limited", "cards": [{"name": "Malevolent Rumble", "count": 20}, {"name": "Forest", "count": 20}]}`), 0o600); err != nil {
		t.Fatal(err)
	}
	_, d, err := deck.Load(reg, file)
	if err != nil {
		t.Fatal(err)
	}
	gm, err := e.New(game.Config{Seed: 2, Names: []string{"p0", "p1"}, Decks: [][]*cards.Card{d, d}, KeepBest: 1, HandTap: hand})
	if err != nil {
		t.Fatal(err)
	}
	g := gm.(*Game)
	answer := func(in decision.Intent) {
		t.Helper()
		in.Seq, in.Player = g.Pending().Seq, g.Pending().Player
		if err := g.Submit(in); err != nil {
			t.Fatal(err)
		}
	}
	for range 200 {
		p := g.Pending()
		if p.Kind != decision.KPriority {
			repairFirst(t, g)
			continue
		}
		if id := spawnOf(g); id != 0 && p.Player == 0 {
			return g, id
		}
		at := map[string]int{}
		for _, o := range p.Options {
			at[o.Kind] = o.Index
		}
		if land, ok := at["play_land"]; ok && p.Player == 0 {
			answer(decision.Intent{Choices: []int{land}})
		} else if a := p.PaymentActions; len(a) > 0 && p.Player == 0 {
			answer(decision.Intent{Payment: &decision.PaymentSelection{ActionID: a[0].ID, Plan: a[0].Plans[0]}})
		} else {
			answer(decision.Intent{Choices: []int{at["pass"]}})
		}
	}
	t.Fatal("no Eldrazi Spawn")
	return nil, 0
}

func spawnOf(g *Game) state.ObjID {
	b := g.Board()
	for i := range b.Objs {
		if o := &b.Objs[i]; o.Zone == state.ZBattlefield && o.Controller == 0 && o.Face().Name == "Eldrazi Spawn Token" {
			return o.ID
		}
	}
	return 0
}

// TestSpawnSacrificedForMana: a person may sacrifice an Eldrazi Spawn for {C} at priority; the mana floats, and the same seat goes on.
func TestSpawnSacrificedForMana(t *testing.T) {
	sacs := func(g *Game) (out []decision.Option) {
		for _, o := range g.Pending().Options {
			if o.Kind == "activate" {
				out = append(out, o)
			}
		}
		return out
	}
	g, _ := withSpawn(t, 0)
	if n := len(sacs(g)); n != 0 {
		t.Errorf("a seat without hand taps is offered %d", n)
	}
	g, id := withSpawn(t, 1)
	at := g.Pending()
	mine := sacs(g)
	if len(mine) != 1 || mine[0].Obj != id || mine[0].Label != "Sacrifice Eldrazi Spawn: add {C}" || at.Options[mine[0].Index-1].Kind != "concede" {
		t.Fatalf("offered %+v", mine)
	}
	if err := g.Submit(decision.Intent{Seq: at.Seq, Player: 0, Choices: []int{mine[0].Index}}); err != nil {
		t.Fatal(err)
	}
	if p := g.Pending(); p.Kind != decision.KPriority || p.Player != 0 || len(sacs(g)) != 0 {
		t.Errorf("afterwards %+v", p)
	}
	if pool := g.Board().Players[0].Pool; spawnOf(g) != 0 || pool[5] != 1 {
		t.Errorf("the Spawn is still there, or no {C} floats: %v", pool)
	}
}

// TestSpawnSacrificedAfterAPass: the other seat has passed in its own turn. A sacrifice is an action, so after it both must pass again
// (CR 117.4), and the other seat can respond to what the sacrifice triggered.
func TestSpawnSacrificedAfterAPass(t *testing.T) {
	g, _ := withSpawn(t, 1)
	pick := func(kind string) {
		t.Helper()
		d := g.Pending()
		for _, o := range d.Options {
			if o.Kind == kind {
				if err := g.Submit(decision.Intent{Seq: d.Seq, Player: d.Player, Choices: []int{o.Index}}); err != nil {
					t.Fatal(err)
				}
				return
			}
		}
		t.Fatalf("no %s in %+v", kind, d.Options)
	}
	for range 100 {
		if b, d := g.Board(), g.Pending(); d.Kind != decision.KPriority {
			repairFirst(t, g)
		} else if b.Active == 1 && d.Player == 1 {
			break
		} else {
			pick("pass")
		}
	}
	pick("pass")
	was := *g.Board()
	if d := g.Pending(); d.Player != 0 || d.Kind != decision.KPriority || was.Active != 1 {
		t.Fatalf("not asked after the other seat's pass: %+v", d)
	}
	pick("activate")
	pick("pass")
	if d, b := g.Pending(), g.Board(); d.Player != 1 || d.Kind != decision.KPriority || b.Step != was.Step || b.Turn != was.Turn {
		t.Errorf("seat 1 was not asked again: %+v in %v", d, b.Step)
	}
}
