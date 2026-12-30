package kgen

import (
	"strings"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// The Creation of Avacyn's three chapters (MH3): a library search exiled face
// down with no RememberChanged$, then SetState TurnFaceUp over Defined$
// ExiledWith, then an Optional$ move of Defined$ ExiledWith onto the
// battlefield.
//
//   - The search: gorge's applyLibrarySearch stamps the face-down marker on
//     the found card and links it ExiledWith the source whether or not the
//     card remembers it. The kernel marks from the resolution's remembered
//     set (ExtExileFaceDown), so the search remembers implicitly and the
//     set is cleared right after; this is invisible only where nothing on
//     the card reads Remembered (fdImplicitRemember).
//   - The turn-up: gorge effSetState's setStateExileTurnUp arm, each
//     face-down exiled-with card turned face up in place (ExtExileTurnUpExw,
//     dirac/zone_exileturnup.go). The face-up reveals touch battlefield
//     objects only, so none is emitted for an exiled card.
//   - The Optional$ move: MayGuardMoveExw asks once when the set holds a card,
//     for the whole set, as gorge's exiledCardsConfirm does (CR 607.3).

func init() { instrOp("ExileTurnUpExw", (*instrCtx).opExileTurnUpExw) }

func (ic *instrCtx) opExileTurnUpExw() error {
	ic.ki.Op, ic.ki.A = kop.OpExt, kop.Const(int(kop.ExtExileTurnUpExw))
	return nil
}

// exwTurnUp lowers SetState TurnFaceUp Defined$ ExiledWith.
func (lc *lowerCtx) exwTurnUp(ps *params) error {
	for _, k := range []string{"Amount", "MinAmount", "Mandatory", "TargetMin", "TargetMax", "RememberChanged", "RevealFirst", "ValidNewFace", "Optional", "Choices", "ValidTgts"} {
		if _, ok := ps.get(k); ok {
			return refuse("SetState TurnFaceUp Defined$ ExiledWith with %s$", k)
		}
	}
	if _, err := lc.exiledWithFilter(); err != nil { // marks the card as a reader of the link
		return err
	}
	ps.consume("Defined")
	lc.emit(lInstr{Op: "ExileTurnUpExw", Note: "the cards exiled with this source turn face up"})
	return nil
}

// exwSingleCard: the card's text says "the exiled card". Every exile it makes is
// a ChangeNum$ 1 library search on a Saga chapter. The set still grows past one
// card when a chapter triggers again (CR 714.2b); "the exiled card" then names them
// all (CR 607.3).
func (lc *lowerCtx) exwSingleCard() bool {
	saga := false
	for _, t := range lc.face.Types {
		if t == "Saga" {
			saga = true
		}
	}
	if !saga {
		return false
	}
	n := 0
	for _, sv := range lc.face.SVars {
		if !strings.Contains(sv, "Destination$ Exile") {
			continue
		}
		if !strings.Contains(sv, "Origin$ Library") || !strings.Contains(sv, "ChangeNum$ 1 ") || strings.Contains(sv, "ChangeZoneAll") {
			return false
		}
		n++
	}
	return n == 1
}

// fdImplicitRemember: a face-down library search into exile without
// RememberChanged$ may remember implicitly for ExtExileFaceDown, the set
// cleared right after, when nothing on the card reads or writes Remembered.
func (lc *lowerCtx) fdImplicitRemember(ps *params, origin, dest int) bool {
	if origin != zLibrary || dest != zExile || !ps.is("ExileFaceDown", "True") || ps.is("RememberChanged", "True") || lc.ab == nil || len(lc.ab.Prog) != 0 {
		return false
	}
	for _, sv := range lc.face.SVars {
		if strings.Contains(sv, "Remember") || strings.Contains(sv, "Forget") {
			return false
		}
	}
	return true
}

// exwPresentCondition lowers ConditionDefined$ ExiledWith | ConditionPresent$
// <card types> ("if it's a creature card"): gorge counts the exiled-with set's
// cards matching the types (at least one, ConditionCompare$ GE1 by default).
// The kernel counts the exile cards matching the exiled-with predicate and the
// types (vCountExile). ok is false for any other condition.
func (lc *lowerCtx) exwPresentCondition(ps *params) (lCond, bool, error) {
	d, okD := ps.get("ConditionDefined")
	cp, okP := ps.get("ConditionPresent")
	if !okD || !okP || strings.TrimSpace(d) != "ExiledWith" {
		return lCond{}, false, nil
	}
	if _, ok := ps.get("ConditionCompare"); ok {
		return lCond{}, true, refuse("ConditionDefined$ ExiledWith with ConditionCompare$")
	}
	tf, err := lc.filter(strings.TrimSpace(cp))
	if err != nil {
		return lCond{}, true, err
	}
	if tf.Players != 0 || len(tf.Clauses) != 1 {
		return lCond{}, true, refuse("ConditionDefined$ ExiledWith ConditionPresent$ %q: not one card filter", cp)
	}
	tc := tf.Clauses[0]
	plain := tc
	plain.Types = 0
	if (plain != lClause{}) {
		return lCond{}, true, refuse("ConditionDefined$ ExiledWith ConditionPresent$ %q: more than card types", cp)
	}
	f, err := lc.exiledWithFilter()
	if err != nil {
		return lCond{}, true, err
	}
	f.Clauses[0].Types |= tc.Types
	ps.consume("ConditionDefined", "ConditionPresent")
	return lCond{Kind: cValue, A: lValue{Kind: vCountExile, F: f}, Op: opGE, B: cst(1)}, true, nil
}
