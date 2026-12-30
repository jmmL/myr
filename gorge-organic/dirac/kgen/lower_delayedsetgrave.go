package kgen

import (
	"strings"

	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/engine/cards"
)

// Glimpse the Impossible (MH3): a spell digs and remembers several cards
// (Dig DigNum$ 3 ChangeNum$ All DestinationZone$ Exile RememberChanged$
// True) and registers an end-step delayed trigger over that whole set,
//
//	DelayedTrigger | RememberObjects$ Remembered | PresentZone$ Exile |
//	  IsPresent$ Card.IsTriggerRemembered | Execute$ TrigChangeAll
//	TrigChangeAll: ChangeZone | Defined$ DelayTriggerRememberedLKI |
//	  Origin$ Exile | Destination$ Graveyard | RememberChanged$ True |
//	  ForgetOtherRemembered$ True | SubAbility$ DBToken
//	DBToken: Token | TokenAmount$ X (Remembered$Amount) | ... | SubAbility$ DBCleanup
//
// "if any of those cards remain exiled, put them into your graveyard, then
// create a token for each card put into your graveyard this way". The
// kernel's DpMany program carries the set (at most four objects; dirac/
// trig_delayedmany.go) and kop.DpManyIfExiled gates the firing on at least
// one carried object still being the same object in exile (the
// intervening-if: none left, the trigger never fires; a recheck at
// resolution with none left moves nothing and makes no token, the same
// outcome). The body is the many-object return to the graveyard
// (kop.RetDelayedMany): the moved cards stay the remembered set, which the
// token count reads (Remembered$Amount), and the Cleanup clears it.

// digSetDelayedGrave reports whether exec and the delayed trigger's node are
// that shape.
func (lc *lowerCtx) digSetDelayedGrave(exec *cards.SA) bool {
	n := lc.curNode
	if n == nil || n.Params["PresentZone"] != "Exile" || n.Params["IsPresent"] != "Card.IsTriggerRemembered" {
		return false
	}
	if exec == nil || exec.API != "ChangeZone" || len(exec.Params) != 6 || exec.Params["SubAbility"] == "" ||
		exec.Params["Defined"] != "DelayTriggerRememberedLKI" || exec.Params["Origin"] != "Exile" ||
		exec.Params["Destination"] != "Graveyard" || exec.Params["RememberChanged"] != "True" ||
		exec.Params["ForgetOtherRemembered"] != "True" {
		return false
	}
	t := exec.Sub
	if t == nil || t.API != "Token" || strings.TrimSpace(lc.face.SVars[strings.TrimSpace(t.Params["TokenAmount"])]) != "Remembered$Amount" {
		return false
	}
	c := t.Sub
	return c != nil && c.API == "Cleanup" && c.Sub == nil && c.Params["ClearRemembered"] == "True" && len(c.Params) <= 2
}

// setGraveMove admits the body's move: the delayed set from exile to the
// graveyard, inside the Glimpse body only.
func (lc *lowerCtx) setGraveMove(origin int, obj lRef) bool {
	return lc.inSetGrave && origin == zExile && obj.Kind == rDelayedRemembered
}

// setGraveBody checks the Glimpse body lowered to the move, the token and
// nothing else, marks the move the many-object return and selects the gated
// many-object program.
func (lc *lowerCtx) setGraveBody(lat *lAbility, in *lInstr) error {
	ops := make([]string, len(lat.Prog))
	for i, x := range lat.Prog {
		ops[i] = x.Op
	}
	if len(lat.Prog) < 2 || lat.Prog[0].Op != "Return" || lat.Prog[0].Obj.Kind != rDelayedRemembered {
		return refuse("delayed dig-set graveyard body lowered to %v", ops)
	}
	// RememberChanged$/ForgetOtherRemembered$ are the kernel body's own rule
	// (the moved cards become the remembered set), so the move keeps only its
	// origin beside the many-object flag
	var keep []string
	for _, f := range strings.Split(lat.Prog[0].CS, "|") {
		if f != "" && f != "Remember" && f != "ForgetOther" {
			keep = append(keep, f)
		}
	}
	lat.Prog[0].CS = strings.Join(append(keep, "DelayedMany"), "|")
	lat.Prog[0].Note = "remember the moved set" // a remembered-set writer for the body's own read (kremWrites)
	in.B = cst(kop.DpManyIfExiled)
	return nil
}
