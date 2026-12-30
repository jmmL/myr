package rules

import (
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
)

// FabricateOnStack reports whether a fabricate ability is on the stack, and
// FabricateAsk whether the pending decision is a resolving one's choice (CR
// 702.123a). The oracle's replays use them for recordings made when that choice
// was announced as the trigger went on the stack.
func (e *Engine) FabricateOnStack() bool {
	for _, id := range e.G.Stack {
		if o := e.G.Obj(id); o != nil && isFabricateChoice(o.Ability) {
			return true
		}
	}
	return false
}

// FabricateAsk: see FabricateOnStack.
func (e *Engine) FabricateAsk() bool {
	d := e.Pending()
	return d != nil && d.Kind == decision.KModes && isFabricateChoice(d.ResumeSA)
}

func isFabricateChoice(sa *cards.SA) bool {
	return sa != nil && sa.API == "GenericChoice" && strings.HasPrefix(sa.Params["Choices"], "__kwFabricate")
}
