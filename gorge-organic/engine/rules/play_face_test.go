package rules

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// playFaceLabels begins the cast an effect makes of name in exile for playCost
// ("" is free), its caster holding energy, and returns the answers to which spell
// it is (nil: no question).
func playFaceLabels(t *testing.T, name, playCost string, energy int32, creatures ...string) (*Engine, state.ObjID, []string) {
	t.Helper()
	e := handEngine(t)
	for _, c := range creatures {
		putOnBattlefield(t, e, 0, corpusCard(t, c))
	}
	e.emit(events.Event{Kind: events.PlayerCounterChange, Player: 0, Counter: "ENERGY", Amount: energy})
	o := e.G.AddObject(corpusCard(t, name), 0)
	o.Zone = state.ZExile
	e.G.SetZone(state.ZExile, 0, append(slices.Clone(e.G.Zone(state.ZExile, 0)), o.ID))
	e.pending = nil
	e.runPlays(&queuedPlays{player: 0, ids: []state.ObjID{o.ID}, ways: []uint8{playWayFront | playWayFace}, free: playCost == "", playCost: playCost})
	if !e.PlayFaceAsk() {
		return e, o.ID, nil
	}
	var got []string
	for _, opt := range e.Pending().Options {
		got = append(got, opt.Label)
	}
	return e, o.ID, got
}

// TestPlayFaceAskOffersWhatCanBeCast: a cast an effect makes asks which spell the
// card is only when both can be cast and paid for (CR 601.2c, 715.3a, 718.3a).
func TestPlayFaceAskOffersWhatCanBeCast(t *testing.T) {
	t.Parallel()
	const mv = "PayEnergy<ConvertedManaCost>"
	for _, c := range []struct {
		name, cost string
		energy     int32
		creatures  []string
		want       []string
		begun      string // the face of the cast begun without a question
	}{
		{"Ondu Knotmaster", "", 0, []string{"Grizzly Bears"}, []string{"Cast Ondu Knotmaster", "Cast Throw a Line"}, ""},
		{"Ondu Knotmaster", "", 0, nil, nil, "Ondu Knotmaster"},
		{"Ondu Knotmaster", mv, 2, []string{"Grizzly Bears"}, nil, "Throw a Line"},
		{"Ondu Knotmaster", mv, 4, []string{"Grizzly Bears"}, []string{"Cast Ondu Knotmaster", "Cast Throw a Line"}, ""},
		{"Frogmyr Enforcer", "", 0, nil, []string{"Cast Frogmyr Enforcer", "Cast Frogmyr Enforcer (prototype)"}, ""},
		{"Frogmyr Enforcer", mv, 4, nil, nil, "Frogmyr Enforcer"},
	} {
		e, id, got := playFaceLabels(t, c.name, c.cost, c.energy, c.creatures...)
		if !slices.Equal(got, c.want) {
			t.Errorf("%s for %q with %d energy: asked %v, want %v", c.name, c.cost, c.energy, got, c.want)
		}
		if o := e.G.Obj(id); c.begun != "" && (o.Zone != state.ZStack || o.Face().Name != c.begun) {
			t.Errorf("%s for %q with %d energy: %s in %v, want %s on the stack", c.name, c.cost, c.energy, o.Face().Name, o.Zone, c.begun)
		}
	}
}
