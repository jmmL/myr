package kgen

// chooseHandOrTop lowers "Reveal a card from your hand or the top of your
// library" (Eladamri, Korvecdal): ChooseCard Mandatory$ True, Reveal$ True over
// ChoiceZone$ Hand,Library with the two alternatives spelled in Choices$. The
// resolving controller picks exactly one card, the library offering its top card
// only (gorge cardChoicesIn over both zones, in object order). The reveal is a
// note with no rules effect of its own; an empty hand and library pose nothing.
func (lc *lowerCtx) chooseHandOrTop(ps *params) error {
	if v := ps.str("Choices"); v != "Card.TopLibrary+YouOwn,Card.YouOwn+inZoneHand" {
		return refuse("ChooseCard ChoiceZone$ Hand,Library Choices$ %q", v)
	}
	if !ps.is("Mandatory", "True") || !ps.is("Reveal", "True") {
		return refuse("ChooseCard ChoiceZone$ Hand,Library without Mandatory$ and Reveal$ True")
	}
	for _, k := range []string{"Defined", "Amount", "MinAmount", "RememberChosen", "ImprintChosen", "ControlledByPlayer", "ValidTgts", "AtRandom", "Optional"} {
		if _, ok := ps.get(k); ok {
			return refuse("ChooseCard ChoiceZone$ Hand,Library with %s$", k)
		}
	}
	ps.consume("ChoiceZone", "ChoiceTitle")
	f, err := lc.filter("Card")
	if err != nil {
		return err
	}
	lc.emit(lInstr{Op: "ChooseCard", Obj: lRef{Kind: rYou}, F: f, C: zHand, CS: "HandOrTop",
		Note: "a card of your hand or the top card of your library"})
	return nil
}

// chosenHandOrTopMove reports the move that follows chooseHandOrTop: the chosen
// card, from the hand or the library it was revealed in, onto the battlefield.
// Nothing happens between the pick and the move, so the origin set restricts
// nothing and the move is lowered from any zone.
func (lc *lowerCtx) chosenHandOrTopMove(ps *params) bool {
	if ps.m["Origin"] != "Library,Hand" || ps.m["Defined"] != "ChosenCard" || ps.m["Destination"] != "Battlefield" || lc.ab == nil {
		return false
	}
	for _, in := range lc.ab.Prog {
		if in.Op == "ChooseCard" && in.CS == "HandOrTop" {
			return true
		}
	}
	return false
}
