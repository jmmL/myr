package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// CR 508.4 for a token copy that enters attacking (Satya, Aetherflux Genius):
// Satya attacks Jace, its trigger copies Grizzly Bears. pick answers the
// defender ask; gone puts Jace into the graveyard before the trigger resolves.
func satyaCopyAttacks(t *testing.T, gone bool, pick func(d *decision.Decision, jace state.ObjID) int) (*Engine, Config, *state.Object, state.ObjID, int) {
	t.Helper()
	reg := searchTestRegistry(t)
	e, cfg := corpusEngineCfg(t, reg,
		[]*cards.Card{lookup(t, reg, "Satya, Aetherflux Genius"), lookup(t, reg, "Grizzly Bears")},
		[]*cards.Card{lookup(t, reg, "Jace, the Mind Sculptor")})
	satya := moveByName(t, e, 0, "Satya, Aetherflux Genius", state.ZBattlefield)
	bears := moveByName(t, e, 0, "Grizzly Bears", state.ZBattlefield)
	jace := moveByName(t, e, 1, "Jace, the Mind Sculptor", state.ZBattlefield)
	e.emit(events.Event{Kind: events.CounterChange, Obj: jace, Counter: "LOYALTY", Amount: 3})
	e.emit(events.Event{Kind: events.DeclareAttackers, Player: 1, Obj: jace, IDs: []state.ObjID{satya}})
	e.putTriggersOnStack()
	asked, targeted := 0, false
	for i := 0; i < 40; i++ {
		d := e.Pending()
		if d == nil {
			t.Fatal("no decision before the trigger resolved")
		}
		choice := 0
		switch {
		case d.Kind == decision.KChoose && d.ResumeKind == "entering_defender":
			asked++
			choice = pick(d, jace)
		case !targeted && d.Kind != decision.KPriority:
			choice = -1
			for _, o := range d.Options {
				if o.Obj == bears {
					choice = o.Index
				}
			}
			if choice < 0 {
				t.Fatalf("the trigger's target ask does not offer the Bears: %+v", d.Options)
			}
			targeted = true
		case d.Kind == decision.KPriority && targeted && len(e.G.Stack) == 0:
			var tok *state.Object
			for _, id := range e.G.Zone(state.ZBattlefield, 0) {
				if o := e.G.Obj(id); o != nil && o.IsToken && o.Face() != nil && o.Face().Name == "Grizzly Bears" {
					tok = o
				}
			}
			if tok == nil {
				t.Fatal("Satya made no copy of the Bears")
			}
			return e, cfg, tok, jace, asked
		}
		submitChoices(t, e, choice)
		if gone && targeted && e.G.Obj(jace).Zone == state.ZBattlefield {
			e.emit(events.Event{Kind: events.MoveZone, Obj: jace, From: state.ZBattlefield, To: state.ZGraveyard})
		}
	}
	t.Fatal("Satya's trigger never resolved")
	return nil, cfg, nil, 0, 0
}

func TestCR508_4CopyTokenChoosesItsDefender(t *testing.T) {
	t.Parallel()
	for _, walker := range []bool{true, false} {
		e, cfg, tok, jace, asked := satyaCopyAttacks(t, false, func(d *decision.Decision, jace state.ObjID) int {
			if d.Player != 0 || len(d.Options) != 2 {
				t.Fatalf("defender ask %+v, want seat 0 choosing between player 1 and Jace", d)
			}
			for _, o := range d.Options {
				if (o.Obj == jace) == walker {
					return o.Index
				}
			}
			t.Fatalf("options %+v lack the wanted defender (walker %v)", d.Options, walker)
			return 0
		})
		want := state.ObjID(0)
		if walker {
			want = jace
		}
		if asked != 1 || !tok.IsAttacking || !tok.Tapped || tok.Attacking != 1 || tok.AttackingBattle != want {
			t.Fatalf("walker %v: asked %d, token attacking=%v tapped=%v player=%d battle=%d, want battle %d",
				walker, asked, tok.IsAttacking, tok.Tapped, tok.Attacking, tok.AttackingBattle, want)
		}
		replayCheck(t, e, cfg)
	}
}

// The planeswalker Satya attacked is gone as the trigger resolves: only player
// 1 is left to attack, so nothing is asked and the token attacks that player.
func TestCR508_4CopyTokenWhenTheAttackedPlaneswalkerIsGone(t *testing.T) {
	t.Parallel()
	e, cfg, tok, _, asked := satyaCopyAttacks(t, true, func(d *decision.Decision, _ state.ObjID) int {
		t.Fatalf("unexpected defender ask %+v", d)
		return 0
	})
	if asked != 0 || !tok.IsAttacking || tok.Attacking != 1 || tok.AttackingBattle != 0 {
		t.Fatalf("asked %d, token attacking=%v player=%d battle=%d, want player 1 with no ask", asked, tok.IsAttacking, tok.Attacking, tok.AttackingBattle)
	}
	replayCheck(t, e, cfg)
}
