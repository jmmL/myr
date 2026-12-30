package kgen

import (
	"fmt"
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
)

// lowerOpeningReveal lowers the reveal form of MayEffectFromOpeningHand
// (Devourer of Destiny: "You may reveal this card from your opening hand. If
// you do, at the beginning of your first upkeep, ..."): a Reveal of Self
// whose sub-ability is an Effect with one one-off Phase$ Upkeep trigger of
// its owner (CR 103.6, 603.7). gorge's registerOpeningEffectTriggers
// (rules/opening_hand.go) registers a one-shot delayed trigger whose source
// is the card, still in hand; the kernel's Leyline ask does the same with a
// your-next-upkeep delayed program (kernel zone_openingreveal.go) over the
// latent body lowered here. done is false for any other action, which the
// caller refuses by its own name.
func (lc *lowerCtx) lowerOpeningReveal(param string) (done bool, why string) {
	sa := cards.ResolveSVar(lc.face.SVars, strings.TrimSpace(param))
	if sa == nil || sa.API != "Reveal" {
		return false, ""
	}
	where := "opening-hand reveal " + strings.TrimSpace(param) + ": "
	rp := newParams(sa.Params)
	if rp.str("RevealDefined") != "Self" {
		return true, where + "not a reveal of the card itself"
	}
	if !strings.Contains(strings.ToLower(rp.str("SpellDescription")), "opening hand") {
		return true, where + "the named SVar is not the opening action (gorge openingActionSVar)"
	}
	rp.consume("SubAbility")
	if u := rp.unread(); len(u) != 0 {
		return true, where + "unread params " + strings.Join(u, " ")
	}
	ef := sa.Sub
	if ef == nil || ef.API != "Effect" || ef.Sub != nil {
		return true, where + "the sub-ability is not one Effect"
	}
	ep := newParams(ef.Params)
	name := ep.str("Triggers")
	if !ep.is("Duration", "Permanent") {
		return true, where + "the Effect is not permanent"
	}
	if u := ep.unread(); len(u) != 0 {
		return true, where + "Effect unread params " + strings.Join(u, " ")
	}
	t, ok := cards.ParseTriggerLine(lc.face.SVars[name])
	if !ok || t.Mode != "Phase" {
		return true, where + "the Effect's trigger is not one Phase trigger"
	}
	tp := newParams(t.Params)
	if tp.str("Phase") != "Upkeep" || tp.str("ValidPlayer") != "You" || !tp.is("OneOff", "True") {
		return true, where + "not a one-off trigger of its owner's upkeep"
	}
	exec := cards.ResolveSVar(lc.face.SVars, tp.str("Execute"))
	tp.consume("Mode", "TriggerDescription")
	if u := tp.unread(); len(u) != 0 {
		return true, where + "trigger unread params " + strings.Join(u, " ")
	}
	if exec == nil {
		return true, where + "the trigger has no body"
	}
	if lc.chainReadsRemembered(exec) {
		return true, where + "the body reads Remembered"
	}
	lat := lc.newLatent("OpeningReveal")
	if err := lc.withAbility(lat, func() error { return lc.chain(exec, nil) }); err != nil {
		return true, fmt.Sprintf("%s%v", where, err)
	}
	lc.out.Leyline = true
	lc.out.LeylineReveal = lat
	return true, ""
}
