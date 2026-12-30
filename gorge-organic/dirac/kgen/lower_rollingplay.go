package kgen

import (
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
)

// lower_rollingplay.go: "exile the top card of your library. You may play it
// until you exile another card with CARDNAME" (Unstable Amulet, Furious
// Rise). The chain is
//
//	ChangeZone Defined$ Imprinted Origin$ Command Destination$ Exile
//	  (exile the previous permission's Effect, imprinted on the source)
//	Cleanup ClearRemembered$ True ClearImprinted$ True
//	Dig DigNum$ 1 ChangeNum$ All DestinationZone$ Exile RememberChanged$ True
//	Effect RememberObjects$ Remembered StaticAbilities$ <MayPlay> Duration$
//	  Permanent ForgetOnMoved$ Exile ImprintOnHost$ True
//
// with a leaves-the-battlefield Cleanup ClearImprinted$ True. The face keeps
// its Imprinted list on the source (lower_imppersist.go's store): the kernel
// imprints the exiled card itself (ImprintRef over the remembered card) where
// gorge imprints the Effect, and the ChangeZone lowers to EndMayImprinted,
// which drops the kept cards' while-exiled permission (the Effect leaving the
// command zone ends its static, CR 611.2a). Cleanup ClearImprinted$ is the
// ordinary kept-list clear (api_flow.go).

// rollingPlayShape reports whether the face's every Imprinted spelling sits
// in a rolling chain or a lone ClearImprinted$ cleanup, with at least one
// chain.
func (lc *lowerCtx) rollingPlayShape() bool {
	f := lc.face
	if f == nil || !f.MentionsParam("ImprintOnHost") {
		return false
	}
	for i := range f.Statics {
		if paramsMention(f.Statics[i].Params, "Imprint") {
			return false
		}
	}
	for i := range f.Repls {
		if paramsMention(f.Repls[i].Params, "Imprint") || chainMentionsImprint(f.Repls[i].With) {
			return false
		}
	}
	chains := 0
	check := func(sa *cards.SA) bool {
		switch {
		case rollingChain(f, sa):
			chains++
			return true
		case sa != nil && sa.API == "Cleanup" && sa.Sub == nil && onlyParams(sa.Params, "ClearImprinted"):
			return true
		}
		return !chainMentionsImprint(sa)
	}
	for _, a := range f.Abilities {
		if !check(a) {
			return false
		}
	}
	for i := range f.Triggers {
		if paramsMention(f.Triggers[i].Params, "Imprint") || !check(f.Triggers[i].Effect) {
			return false
		}
	}
	return chains > 0
}

// rollingChain reports whether sa is the four-node rolling chain.
func rollingChain(f *cards.Face, sa *cards.SA) bool {
	is := func(p map[string]string, k, v string) bool { return strings.TrimSpace(p[k]) == v }
	if sa == nil || sa.API != "ChangeZone" || !is(sa.Params, "Defined", "Imprinted") ||
		!is(sa.Params, "Origin", "Command") || !is(sa.Params, "Destination", "Exile") {
		return false
	}
	c := sa.Sub
	if c == nil || c.API != "Cleanup" || !is(c.Params, "ClearImprinted", "True") || !is(c.Params, "ClearRemembered", "True") {
		return false
	}
	d := c.Sub
	if d == nil || d.API != "Dig" || !is(d.Params, "DigNum", "1") || !is(d.Params, "DestinationZone", "Exile") ||
		!is(d.Params, "RememberChanged", "True") || paramsMention(d.Params, "Imprint") {
		return false
	}
	e := d.Sub
	if e == nil || e.API != "Effect" || e.Sub != nil || !is(e.Params, "ImprintOnHost", "True") ||
		!is(e.Params, "RememberObjects", "Remembered") || !is(e.Params, "Duration", "Permanent") ||
		!is(e.Params, "ForgetOnMoved", "Exile") {
		return false
	}
	ss, ok := cards.ParseStaticLines(f.SVars[strings.TrimSpace(e.Params["StaticAbilities"])])
	return ok && len(ss) == 1 && ss[0].Mode == "Continuous" && strings.TrimSpace(ss[0].Params["MayPlay"]) == "True"
}

// chainMentionsImprint reports whether any node of the chain names an imprint.
func chainMentionsImprint(sa *cards.SA) bool {
	for n := sa; n != nil; n = n.Sub {
		if paramsMention(n.Params, "Imprint") {
			return true
		}
	}
	return false
}

// onlyParams reports whether p holds key (True) and nothing but descriptions.
func onlyParams(p map[string]string, key string) bool {
	if strings.TrimSpace(p[key]) != "True" {
		return false
	}
	for k := range p {
		if k != key && k != "StackDescription" && k != "SpellDescription" {
			return false
		}
	}
	return true
}

// rollingEnd lowers the chain's head, the previous permission's end. done is
// false for any other ChangeZone.
func (lc *lowerCtx) rollingEnd(ps *params) bool {
	if !lc.rollingPlay || ps.peek("Defined") != "Imprinted" || ps.peek("Origin") != "Command" || ps.peek("Destination") != "Exile" {
		return false
	}
	ps.consume("Defined", "Origin", "Destination")
	lc.emit(lInstr{Op: "EndMayImprinted", Note: "the permission over the card last exiled with this ends"})
	return true
}

// rollingImprint is the chain's Effect rider: the remembered card, just given
// its while-exiled permission, is kept on the source for the next end.
func (lc *lowerCtx) rollingImprint() {
	lc.emit(lInstr{Op: "ImprintRef", Obj: lRef{Kind: rRemembered}, Note: "the exiled card is kept on the source (ImprintOnHost$)"})
}
