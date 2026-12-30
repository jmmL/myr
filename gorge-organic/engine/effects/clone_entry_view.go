package effects

import (
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// cloneExceptSpec reads a Clone body's characteristic exceptions (CR 707.9a/b)
// from its parameters: types, colours, power and toughness, mana cost and
// keywords. A Changeling grant comes back apart: "except it has changeling" is a
// characteristic-defining ability, which effClone registers as its own effect. The
// SVar, trigger and ability grants need the grantor's table and are effClone's.
func cloneExceptSpec(h Host, c *Ctx, cp *CloneParams) (exc copyExceptSpec, changeling []string) {
	exc = copyExceptSpec{addTypes: cp.TypeAdds, removeCardTypes: cp.RemoveCardTypes,
		removeCreatureTypes: cp.RemoveCreatureTypes || cp.SetCreatureTypes, removeSubTypes: cp.RemoveSubTypes,
		removeLegendary: cp.NonLegendary, noManaCost: cp.NoManaCost && cp.Embalm}
	exc.setPowerPresent, exc.setPower = clonePT(h, c, cp.SetPower)
	exc.setToughnessPresent, exc.setToughness = clonePT(h, c, cp.SetToughness)
	if cp.SetColor != "" && cp.SetColorOK {
		// SetColor$ is an overwrite (CR 613.1e "becomes"), and an empty list
		// (Colorless) overwrites to colourless: the presence bit is apart from
		// the letters for exactly that case.
		exc.setColors, exc.setColorsPresent = cp.SetColors, true
	}
	if cp.AddColors != "" && cp.AddColorsOK {
		exc.addColors = cp.AddColorsL // additive (CR 707.9b)
	}
	for _, k := range cp.AddKeywords {
		if cards.KeywordHeadIDOf(k) == cards.KeywordHeadIDOf("Changeling") {
			changeling = append(changeling, k)
		} else {
			exc.keywords = append(exc.keywords, k)
		}
	}
	return exc, changeling
}

// ApplyCloneEntryView gives entrant, already on h's battlefield, the
// characteristics it has as the copy of src that its as-enters Clone body sa
// makes it (CR 707.5, 614.12). h must be a private view of the game: the events
// are applied through apply and logged nowhere. The rules engine sizes the
// counters a permanent enters with on such a view, where Cursed Mirror copying a
// creature is a creature. Changeling rides as a plain keyword here: the view needs
// no effect of its own to expire.
func ApplyCloneEntryView(h Host, entrant, src state.ObjID, sa *cards.SA, apply func(events.Event)) {
	g := h.Game()
	o := g.Obj(entrant)
	if o == nil {
		return
	}
	cp := CloneOf(sa)
	c := &Ctx{Source: entrant, Controller: o.Controller}
	exc, changeling := cloneExceptSpec(h, c, cp)
	exc.keywords = append(exc.keywords, changeling...)
	exc = cloneEmbalmGate(exc, cp, o)
	ev := events.Event{Kind: events.ClonePermanent, Obj: entrant, IDs: []state.ObjID{src}, Player: o.Controller, Text: cp.NewName}
	if kw := cloneIfNewPayload(h, c, cp, src); kw != "" {
		ev.Counter = "ifnew " + kw
	}
	apply(ev)
	if x := copyExceptions(g.Obj(entrant), exc); !x.Empty() {
		apply(events.Event{Kind: events.CopyExcept, Obj: entrant, Text: x.Text()})
	}
}
