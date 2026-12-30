package kgen

import "strings"

// playAltCost reads a Play's PlayCost$, the cost paid rather than the chosen
// card's mana cost (CR 118.9). gorge's beginPlay prices the token per chosen
// card (pricePlayCost) and replaces the mana cost with it, additional costs and
// cost modifiers riding as on any cast (CR 601.2f); a YES the cost cannot be
// paid for is declined with a Note, the card left where it is. The kernel casts
// the pick as a free cast whose payment also takes the cost (OpCastFree's B
// bits). Two spellings lower, each to its CastFree flag:
//   - PayEnergy<ConvertedManaCost> (Amped Raptor: "by paying an amount of {E}
//     equal to its mana value"): EnergyMV, dirac/cast_freeenergy.go;
//   - Discard<1/Card> (The Infamous Cruelclaw: "by discarding a card"):
//     DiscardOne, dirac/cast_freediscard.go.
//
// Any other PlayCost$ refuses here: params.get marks the key read, so play's
// own sweep of unread keys no longer sees it, and the card would be cast for
// its mana cost.
func playAltCost(ps *params) (string, error) {
	v, ok := ps.get("PlayCost")
	if !ok {
		return "", nil
	}
	if ps.is("WithoutManaCost", "True") {
		return "", refuse("Play PlayCost$ beside WithoutManaCost$ True")
	}
	switch strings.ToLower(strings.TrimSpace(v)) {
	case "payenergy<convertedmanacost>":
		return "EnergyMV", nil
	case "discard<1/card>":
		return "DiscardOne", nil
	}
	return "", refuse("Play PlayCost$ %q", v)
}
