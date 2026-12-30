package effects

import (
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/state"
)

// Casting a card an effect lets a player cast as it resolves as its Adventure,
// or prototyped (CR 715.3, 718.3): the player chooses as they cast it, and only
// the chosen characteristics decide whether the cast is legal (CR 715.3a,
// 718.3a). The rules package owns the faces and the question (play_face.go
// there); this file decides which cards the effect may offer for them.

// playFaceHost is castProhibitedHost's sibling for the other ways to cast a
// card. PlayFaceCastable reports whether p could cast id now as its Adventure or
// prototyped, for a play that allows the resulting spell.
type playFaceHost interface {
	PlayFaceCastable(p state.PlayerID, id state.ObjID, allowed func(f *cards.Face, mv int32) bool) bool
}

// PlayAllowsFace reports whether the Play sa allows a spell with f's
// characteristics and mana value mv. A Valid$ filter names cards, which the
// card's normal characteristics decide (CR 715.4); a ValidSA$ filter that is not
// headed "Spell" reads the card too, as the kernel does.
func PlayAllowsFace(c *Ctx, sa *cards.SA, f *cards.Face, mv int32) bool {
	spec := strings.TrimSpace(sa.ParamStr(cards.PKValidSA))
	if spec == "" {
		return true
	}
	for alt := range strings.SplitSeq(spec, ",") {
		if head, _, _ := strings.Cut(strings.TrimSpace(alt), "."); head != "Spell" {
			return false
		}
	}
	return validSAOKAt(f, mv, spec, c.resolveNumericRHS)
}

// PlayAllowsCard reports whether the Play sa's ValidSA$ allows the card cast as
// it is, with the face f.
func PlayAllowsCard(c *Ctx, sa *cards.SA, f *cards.Face) bool {
	spec := strings.TrimSpace(sa.ParamStr(cards.PKValidSA))
	return spec == "" || validSAOK(f, spec, c.resolveNumericRHS)
}

// addFaceCandidates is candidates, a part of found, with the cards of found that
// playCtl can cast another way, in found's order. A play of a copy
// (CopyCard$) is left alone.
func addFaceCandidates(h Host, c *Ctx, sa *cards.SA, playCtl state.PlayerID, found, candidates []state.ObjID) []state.ObjID {
	fh, ok := h.(playFaceHost)
	if !ok || strings.EqualFold(strings.TrimSpace(sa.ParamStr(cards.PKCopyCard)), "True") {
		return candidates
	}
	var out []state.ObjID
	for _, id := range found {
		if slices.Contains(candidates, id) || fh.PlayFaceCastable(playCtl, id, func(f *cards.Face, mv int32) bool { return PlayAllowsFace(c, sa, f, mv) }) {
			out = append(out, id)
		}
	}
	return out
}
