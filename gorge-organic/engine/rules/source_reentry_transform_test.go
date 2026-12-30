package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// CR 400.7, 701.28f: an activated "transform" whose source left the battlefield
// and came back before it resolved does nothing to the new object.
func TestActivatedTransformSkipsAReturnedSource(t *testing.T) {
	const name = "Jetfire, Ingenious Scientist"
	for _, flicker := range []bool{false, true} {
		e, _ := fdnCensusEngine(t, name, "Cloudshift")
		src := moveByName(t, e, 0, name, state.ZBattlefield)
		shift := moveByName(t, e, 0, "Cloudshift", state.ZHand)
		e.emit(events.Event{Kind: events.FlipFace, Obj: src, Amount: 1})
		addMana(t, e, 0, "UUU")
		act := -1
		for _, o := range e.Pending().Options {
			if o.Kind == "ability" && o.Obj == src {
				act = o.Index
			}
		}
		if act < 0 {
			t.Fatalf("no activation on %d: %+v", src, e.Pending().Options)
		}
		submitChoices(t, e, act)
		if len(e.G.Stack) == 0 {
			t.Fatalf("precondition: no ability on the stack, pending %+v", e.Pending())
		}
		if flicker {
			addMana(t, e, 0, "W")
			idx := -1
			for _, o := range e.Pending().Options {
				if o.Kind == "cast" && o.Obj == shift {
					idx = o.Index
				}
			}
			if idx < 0 {
				t.Fatalf("no cast option for Cloudshift: %+v", e.Pending().Options)
			}
			submitChoices(t, e, idx)
			submitTarget(t, e, src)
		}
		passUntilStackEmpty(t, e, 30)
		if o := e.G.Obj(src); o.Zone != state.ZBattlefield || o.FaceIdx != 0 {
			t.Errorf("flicker=%v: zone %v face %d, want the front face on the battlefield", flicker, o.Zone, o.FaceIdx)
		}
	}
}
