package kgen

import (
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
)

// A CR 605.1a reveal-for-mana chain (kop.Ability.ManaReveal):
//
//	A:AB$ Reveal | Cost$ T | RevealValid$ <filter> | AnyNumber$ True | RememberRevealed$ True | SubAbility$ DBMana
//	SVar:DBMana:DB$ Mana | Produced$ <single colour> | Amount$ <Remembered$Amount[/Twice]> [| RestrictValid$ <r>] | SubAbility$ DBCleanup
//	SVar:DBCleanup: a Cleanup that clears the remembered cards
//
// Gorge classifies this chain as a CR 605.1a mana ability
// (cards.IsManaAbilitySA / ManaChainProduction: no target, no loyalty marker,
// no library move) and resolves it off the stack. The head's RevealValid$
// filter lowers into ab.Prog[0] via lc.reveal (OpChooseMove from=Hand|Remember|Reveal),
// and the mana node carries the single fixed colour, per-card factor (1 or 2),
// and optional spend restriction (e.g. CostContainsX on Rosheen, Roaring Prophet).
var (
	revealManaHeadParams    = []string{"AB", "Cost", "RevealValid", "AnyNumber", "RememberRevealed", "SubAbility", "SpellDescription"}
	revealManaNodeParams    = []string{"DB", "Produced", "Amount", "RestrictValid", "SubAbility"}
	revealManaCleanupParams = []string{"DB", "ClearRemembered"}
)

// revealManaFactor returns the per-revealed-card mana multiplier for mana's
// Amount$ (1 for absent/"1"/"Remembered$Amount", 2 for "Remembered$Amount/Twice"),
// or 0 if Amount$ is another shape.
func (lc *lowerCtx) revealManaFactor(mana *cards.SA) int {
	raw := strings.TrimSpace(mana.Params["Amount"])
	if raw == "" || raw == "1" {
		return 1
	}
	expr := raw
	if lc.face != nil && lc.face.SVars != nil {
		if sv, ok := lc.face.SVars[raw]; ok {
			expr = strings.TrimSpace(sv)
		}
	}
	switch expr {
	case "Remembered$Amount":
		return 1
	case "Remembered$Amount/Twice":
		return 2
	default:
		return 0
	}
}

// revealManaChain reports whether sa is the exact CR 605.1a
// AB$ Reveal -> DB$ Mana -> DB$ Cleanup chain lowered here.
func (lc *lowerCtx) revealManaChain(sa *cards.SA) bool {
	if sa == nil || sa.Kind != "AB" || sa.API != "Reveal" || sa.Sub == nil || sa.Sub.API != "Mana" {
		return false
	}
	if strings.TrimSpace(sa.Params["Cost"]) != "T" ||
		!strings.EqualFold(strings.TrimSpace(sa.Params["AnyNumber"]), "True") ||
		!strings.EqualFold(strings.TrimSpace(sa.Params["RememberRevealed"]), "True") ||
		strings.TrimSpace(sa.Params["RevealValid"]) == "" ||
		!paramsWithin(sa.Params, revealManaHeadParams) {
		return false
	}
	if dbManaExcluded(sa) || !cards.IsManaAbilitySA(sa) {
		return false
	}
	mana, clr := sa.Sub, sa.Sub.Sub
	if clr == nil || clr.API != "Cleanup" || clr.Sub != nil ||
		!strings.EqualFold(strings.TrimSpace(clr.Params["ClearRemembered"]), "True") ||
		!paramsWithin(mana.Params, revealManaNodeParams) ||
		!paramsWithin(clr.Params, revealManaCleanupParams) {
		return false
	}
	prod := strings.TrimSpace(mana.Params["Produced"])
	if len(prod) != 1 || !strings.Contains("WUBRGC", prod) {
		return false
	}
	return lc.revealManaFactor(mana) > 0
}

// revealManaHead reports whether sa lowers as a printed Reveal-for-mana ability.
func (lc *lowerCtx) revealManaHead(sa *cards.SA) bool {
	return lc.granted == 0 && lc.revealManaChain(sa)
}

// lowerRevealMana lowers the Reveal-for-mana chain into ab (kind akMana):
// ab.Prog[0] holds the reveal filter (via lc.reveal), and ab.Mana carries the
// single fixed colour, per-card multiplier, optional restriction, and Reveal flag.
func (lc *lowerCtx) lowerRevealMana(sa *cards.SA, ps *params, ab *lAbility) error {
	if err := lc.reveal(ps); err != nil {
		return err
	}
	ps.consume("SubAbility")
	mana := sa.Sub
	mp := newParams(mana.Params)
	prod := strings.TrimSpace(mp.str("Produced"))
	mp.consume("Produced", "Amount", "SubAbility")
	factor := lc.revealManaFactor(mana)
	if factor <= 0 {
		return refuse("Reveal mana ability Amount$ %q", mana.Params["Amount"])
	}
	restr, err := lc.dbManaRestrict(mp)
	if err != nil {
		return err
	}
	if left := mp.unread(); len(left) > 0 {
		return refuse("Reveal mana node unread params %v", left)
	}
	ab.Mana = &lMana{Colors: prod, Amount: cst(factor), Reveal: true, Restrict: restr}
	if left := ps.unread(); len(left) > 0 {
		return refuse("Reveal mana unread params %v", left)
	}
	return nil
}
