package effects

import (
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/state"
)

// countsAsMoved reports whether RememberChanged$ of the move sa remembers id,
// just moved to the zone to. A move to a graveyard whose next link makes tokens
// is "create a token for each card put into your graveyard this way" (Glimpse
// the Impossible): a move a replacement sent elsewhere (Necrodominance: "exile
// it instead") never happened (CR 614.6), so that card does not count. Any
// other body remembers the card wherever it went: it may go on to find it there
// (CR 400.7j; Grenzo, Dungeon Warden's "if it's a creature card").
func countsAsMoved(h Host, sa *cards.SA, id state.ObjID, to state.Zone) bool {
	if to != state.ZGraveyard || sa.Sub == nil || sa.Sub.API != "Token" {
		return true
	}
	o := h.Game().Obj(id)
	return o != nil && o.Zone == to
}
