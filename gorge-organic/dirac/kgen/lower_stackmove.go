package kgen

import (
	"strings"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// isStackTargetMove reports an Origin$ Stack ChangeZone that names a stack
// object: a TargetType$, a Card.inZoneStack ValidTgts$, or a TgtZone$ Stack.
func isStackTargetMove(ps *params) bool {
	if ps.str("Origin") != "Stack" {
		return false
	}
	_, tt := ps.m["TargetType"]
	return tt || ps.str("ValidTgts") == "Card.inZoneStack" || ps.str("TgtZone") == "Stack"
}

// stackToZone lowers ChangeZone Origin$ Stack TargetType$ Spell (gorge
// effChangeZone's targeted stack arm: Hullbreaker Horror's "return target
// spell you don't control to its owner's hand", Mindbreak Trap's "exile any
// number of target spells"): the countered-spell move of OpCounter with
// kop.CtrDestMove, so a spell that can't be countered still moves. Hand takes
// one target; Exile takes the any-number shape only, so a one-target stack
// exile (Gale's Redirection, which also carries RememberChanged) keeps its
// earlier refusal. A TgtZone$ Stack with no TargetType$ names the same stack
// object (gorge targetZoneDecl: the zone decides, the default type tokens are
// spells; Take It Back's Card.inZoneStack, A-Hullbreaker Horror's
// Card.YouDontCtrl).
func (lc *lowerCtx) stackToZone(ps *params) error {
	if ps.str("Destination") == "Library" {
		return lc.stackToLibraryEnd(ps)
	}
	dest := map[string]int{"Hand": kop.CtrDestHand, "Exile": kop.CtrDestExile}[ps.str("Destination")]
	if tt := ps.str("TargetType"); tt != "Spell" && tt != "" || ps.str("TgtZone") != "Stack" || dest == 0 {
		return refuse("ChangeZone Origin$ Stack shape")
	}
	ps.consume("Origin", "Destination", "TgtZone", "TargetType", "TgtPrompt")
	f, err := lc.filter(ps.str("ValidTgts"))
	if err != nil {
		return err
	}
	lt := lTarget{F: f, Zone: zStack, Spell: true}
	if dest == kop.CtrDestExile {
		anyNumber, err := lc.stackAnyNumber(ps, &lt)
		if err != nil {
			return err
		}
		if !anyNumber {
			return refuse("ChangeZone Origin$ Stack shape")
		}
	}
	t := lc.addTarget(lt)
	lc.emit(lInstr{Op: "Counter", Obj: lRef{Kind: rTarget, N: t}, C: dest | kop.CtrDestMove})
	return nil
}

// stackAnyNumber reads Mindbreak Trap's "any number of target spells":
// TargetMin$ 0 with a TargetMax$ SVar of Count$ValidStack Card. gorge counts
// every object on the stack (cbCard matches any; count_body_zone.go scans
// the one shared stack once), and the casting spell is already there when its
// targets are announced (CR 601.2a, 601.2c), so the bound always exceeds the
// spells the slot can take (a spell cannot target itself, CR 115.5): the
// slot is "up to" a maximum that never binds, and choosing every candidate
// still ends on gorge's done-only ask. The kernel holds that as the widest
// literal bound (tgtBoundsV's 254). The bool reports the exact shape; no
// TargetMin$ / TargetMax$ (Gale's Redirection) or any other bound refuses.
func (lc *lowerCtx) stackAnyNumber(ps *params, lt *lTarget) (bool, error) {
	tmin, hasMin := ps.get("TargetMin")
	tmax, hasMax := ps.get("TargetMax")
	if !hasMin && !hasMax {
		return false, nil
	}
	if strings.TrimSpace(tmin) != "0" || strings.TrimSpace(lc.face.SVars[strings.TrimSpace(tmax)]) != "Count$ValidStack Card" {
		return false, refuse("ChangeZone Origin$ Stack TargetMin$ %q TargetMax$ %q: only 0 up to Count$ValidStack Card is read", tmin, tmax)
	}
	lt.Min, lt.Max = cst(0), cst(254)
	return true, nil
}

// stackToLibraryEnd lowers Subtlety's "choose up to one target creature spell
// or planeswalker spell. Its owner puts it on the top or bottom of their
// library": ChangeZone Origin$ Stack to Library with AlternativeDecider$
// TargetedOwner, the spell-only form of permOrSpellMove's owner-asked move
// (OpToLibraryChoice; the answer moves a spell by dirac topBottomStack, so
// "can't be countered" does not stop it and a flashback-family cast is exiled
// instead). ValidTgts$ is a list of Card.inZoneStack+<type> alternatives.
func (lc *lowerCtx) stackToLibraryEnd(ps *params) error {
	if _, ok := ps.get("LibraryPosition"); ok || ps.str("AlternativeDecider") != "TargetedOwner" ||
		ps.str("DestinationAlternative") != "Library" || ps.str("LibraryPositionAlternative") != "-1" ||
		ps.str("TgtZone") != "Stack" {
		return refuse("ChangeZone Origin$ Stack to Library shape")
	}
	if tt, ok := ps.get("TargetType"); ok && tt != "Spell" {
		return refuse("ChangeZone Origin$ Stack TargetType$ %q", tt)
	}
	vt := ps.str("ValidTgts")
	var alts []string
	for _, c := range strings.Split(vt, ",") {
		typ, ok := strings.CutPrefix(strings.TrimSpace(c), "Card.inZoneStack+")
		if !ok {
			return refuse("ChangeZone Origin$ Stack ValidTgts$ %q", vt)
		}
		alts = append(alts, "Card."+typ)
	}
	f, err := lc.filter(strings.Join(alts, ","))
	if err != nil {
		return err
	}
	if len(lc.chainT) != 0 {
		return refuse("ChangeZone Origin$ Stack to Library beside an earlier target slot")
	}
	lt := lTarget{F: f, Zone: zStack, Spell: true}
	if ps.str("TargetMin") == "0" && ps.str("TargetMax") == "1" {
		lt.Min, lt.Max = cst(0), cst(1)
	} else if _, ok := ps.get("TargetMin"); ok {
		return refuse("ChangeZone Origin$ Stack to Library target bounds")
	}
	ps.consume("Origin", "Destination", "TgtPrompt")
	t := lc.addTarget(lt)
	lc.emit(lInstr{Op: "ToLibrary", Obj: lRef{Kind: rTarget, N: t}, C: 3, Note: "the spell's owner chooses top or bottom"})
	return nil
}
