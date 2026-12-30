package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// TestUnpaidPlayOffersOnlyPayableLife: a play posed before it is paid (PoseUnpaid)
// leaves the mana to its payment, but no life its player can't pay: more than they
// have (CR 119.4), or any at all while their life total can't change (CR 119.8).
// Scurrilous Sentry ({3}{B}) beside K'rrik and three Swamps, a game of the MH3
// rehearsal: Flare of Fortitude had resolved, and the bots' menu rightly lacked it.
func TestUnpaidPlayOffersOnlyPayableLife(t *testing.T) {
	t.Parallel()
	reg := testutil.CorpusRegistry(t)
	for _, c := range []struct {
		name  string
		life  int32
		extra []string
		want  bool
	}{
		{"life to spare", 5, nil, true},
		{"exactly the life", 2, nil, true},
		{"too little life", 1, nil, false},
		{"life total can't change", 5, []string{"Platinum Emperion"}, false},
	} {
		t.Run(c.name, func(t *testing.T) {
			t.Parallel()
			life := c.life
			fails, _, r := runOracleScenario(reg, oracleScenario{Setup: map[string]oracleSeat{"p0": {
				Life:        &life,
				Hand:        []string{"Scurrilous Sentry"},
				Battlefield: append([]string{"K'rrik, Son of Yawgmoth", "Swamp", "Swamp", "Swamp"}, c.extra...),
			}}})
			if len(fails) != 0 {
				t.Fatal(fails)
			}
			sentry, err := r.resolve("p0:Scurrilous Sentry")
			if err != nil {
				t.Fatal(err)
			}
			e := r.e
			if !e.PoseUnpaid() {
				t.Fatal("no priority decision pending")
			}
			d := e.Pending()
			cast := -1
			for _, o := range d.Options {
				if o.Kind == "cast" && o.Obj == sentry {
					cast = o.Index
				}
			}
			if cast < 0 {
				t.Fatalf("the cast is not posed: %+v", d.Options)
			}
			if err := e.SubmitUnpaid(decision.Intent{Seq: d.Seq, Player: d.Player, Choices: []int{cast}}); err != nil {
				t.Fatal(err)
			}
			mana, paysLife := false, false
			for _, o := range e.Pending().Options {
				mana = mana || o.Kind == "pay_B"
				paysLife = paysLife || o.Kind == "pay_life"
			}
			if !mana || paysLife != c.want {
				t.Errorf("{B} offered %v, 2 life offered %v, want true and %v: %+v", mana, paysLife, c.want, e.Pending().Options)
			}
		})
	}
}

// TestAnnouncedLifeMustStillBePayable: life announced for a Phyrexian pip or for X
// must still be there after the window's mana abilities, Mana Confluence's 1 life
// among them (CR 119.4), else the play is reversed (CR 733.1) instead of taking the
// player below 0. Life for X counts against the life offered for a pip too.
func TestAnnouncedLifeMustStillBePayable(t *testing.T) {
	t.Parallel()
	reg := testutil.CorpusRegistry(t)
	for _, c := range []struct {
		name    string
		card    string
		board   []string
		life, x int32
		pipLife bool // 2 life is offered for the pip, and taken
		left    int32
		cast    bool
	}{
		{"pip, no life in the window", "Vault Skirge", []string{"Island"}, 3, 0, true, 1, true},
		{"pip and Confluence", "Vault Skirge", []string{"Mana Confluence"}, 4, 0, true, 1, true},
		{"pip and Confluence, 1 short", "Vault Skirge", []string{"Mana Confluence"}, 2, 0, true, 1, false},
		{"X and Confluence", "Toxic Deluge", []string{"Mana Confluence", "Swamp", "Swamp"}, 4, 2, false, 1, true},
		{"X and Confluence, 1 short", "Toxic Deluge", []string{"Mana Confluence", "Swamp", "Swamp"}, 2, 2, false, 1, false},
		{"X and pip", "Toxic Deluge", []string{"Swamp", "Swamp", "Swamp", "K'rrik, Son of Yawgmoth"}, 5, 2, true, 1, true},
		{"X leaves none for the pip", "Toxic Deluge", []string{"Swamp", "Swamp", "Swamp", "K'rrik, Son of Yawgmoth"}, 5, 4, false, 1, true},
	} {
		t.Run(c.name, func(t *testing.T) {
			t.Parallel()
			life := c.life
			fails, _, r := runOracleScenario(reg, oracleScenario{Setup: map[string]oracleSeat{"p0": {
				Life: &life, Hand: []string{c.card}, Battlefield: c.board,
			}}})
			if len(fails) != 0 {
				t.Fatal(fails)
			}
			card, err := r.resolve("p0:" + c.card)
			if err != nil {
				t.Fatal(err)
			}
			e := r.e
			if !e.PoseUnpaid() {
				t.Fatal("no priority decision pending")
			}
			submit, offered := e.SubmitUnpaid, false
			for range 12 {
				d := e.Pending()
				if d == nil {
					break
				}
				pick := -1
				for _, o := range d.Options {
					switch {
					case o.Kind == "cast" && o.Obj == card && submit != nil,
						o.Kind == "x" && int32(o.Amount) == c.x,
						o.Kind == "activate" && d.Kind == decision.KChoose && pick < 0,
						o.Kind == "mana" && pick < 0,
						o.Kind == "pay_B" && pick < 0,
						o.Kind == "pay_W" && pick < 0,
						o.Kind == "pay_life":
						pick = o.Index
					}
					offered = offered || o.Kind == "pay_life"
				}
				if pick < 0 || d.Kind == decision.KPriority && submit == nil {
					break
				}
				in := decision.Intent{Seq: d.Seq, Player: d.Player, Choices: []int{pick}}
				if submit != nil {
					err, submit = submit(in), nil
				} else {
					err = e.Submit(in)
				}
				if err != nil {
					t.Fatal(err)
				}
			}
			if offered != c.pipLife {
				t.Errorf("2 life offered %v, want %v", offered, c.pipLife)
			}
			if got := e.G.Obj(card).Zone == state.ZStack; got != c.cast {
				t.Errorf("cast %v, want %v (pending %+v)", got, c.cast, e.Pending())
			}
			if got := e.G.Players[0].Life; got != c.left {
				t.Errorf("%d life left, want %d", got, c.left)
			}
		})
	}
}
