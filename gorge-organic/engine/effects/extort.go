package effects

import (
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/events"
)

func init() { Register("Extort", effExtort) }

// effExtort is the paid half of CR 702.101a: "Whenever you cast a spell, you
// may pay {W/B}. If you do, each opponent loses 1 life and you gain that much
// life." The {W/B} is the trigger's own Cost$ (engine/cards/kw_extort.go), so
// this body runs only once it was paid. "That much" is the life the opponents
// really lost: none from one whose total can't change (CR 119.8, Flare of
// Fortitude), two from one whose loss is doubled.
func effExtort(h Host, c *Ctx, _ *cards.SA) {
	n := int32(0)
	for _, p := range h.Game().AliveFrom(c.Controller) {
		if p == c.Controller {
			continue
		}
		n += loseLifeN(h, p, 1)
	}
	if n > 0 {
		h.Emit(events.Event{Kind: events.LifeChange, Player: c.Controller, Amount: n})
	}
}
