package oracle

import (
	"strings"

	"github.com/adams-shaun/gorge/dirac/canon"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
)

// emergeGranted reports whether gorge's cast mode is a cast through a granted
// emerge: "emerged_grant_2" beside a printed one, else the "emerged" of a card
// that prints no Emerge (rules/emerge.go emergeCostFor). The kernel's is its own
// action (kw_emerge.go emergeGrantAct).
func (g *GorgeSide) emergeGranted(mode string, id state.ObjID) bool {
	if strings.HasPrefix(mode, "emerged_grant_") {
		return true
	}
	if mode != "emerged" {
		return false
	}
	o := g.E.G.Obj(id)
	if o == nil || o.Face() == nil {
		return false
	}
	_, printed := o.Face().KeywordParam("Emerge")
	return !printed
}

// escapeAction is gorge's escape cast option, told apart from the retrace cast of
// the same card (canon.EscapeCode).
func (g *GorgeSide) escapeAction(o *decision.Option) Canon {
	return Pack(ActCast, g.id.ref(g.E.G, o.Obj), RefNone, canon.EscapeCode(g.E.HasKeyword(o.Obj, "Retrace"))|uint8(o.AltCostIndex)<<4)
}
