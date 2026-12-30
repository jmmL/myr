package spellbench

import (
	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/server/spellbench/protocol"
)

func decisionKind(d *protocol.SeatDecision) (dirac.DecisionKind, dirac.ChoiceKind) {
	s := d.Candidates[0].Semantic
	switch s.Kind {
	case "pass", "play_land", "cast_spell", "activate_mana_ability", "activate_ability", "special_action":
		return dirac.DkPriority, dirac.ChNone
	case "declare_attack":
		return dirac.DkAttackers, dirac.ChNone
	case "declare_block":
		return dirac.DkBlockers, dirac.ChNone
	case "mulligan":
		return dirac.DkMulligan, dirac.ChNone
	case "choose_target", "finish_target_selection":
		return dirac.DkTarget, dirac.ChNone
	case "choose_spell_mode":
		return dirac.DkModes, dirac.ChNone
	case "choose_number":
		if label(s, "purpose") == "x_value" {
			return dirac.DkChoose, dirac.ChX
		}
	case "order_pick":
		switch label(s, "purpose") {
		case "mulligan_bottom":
			return dirac.DkChoose, dirac.ChBottom
		case "triggers":
			return dirac.DkTriggerOrder, dirac.ChNone
		case "library_top", "arrangement":
			return dirac.DkChoose, dirac.ChArrange
		}
	case "arrange_card":
		switch label(s, "purpose") {
		case "scry":
			return dirac.DkChoose, dirac.ChScry
		case "surveil":
			return dirac.DkChoose, dirac.ChSurveil
		}
	case "select_object", "finish_selection", "choose_cost_target":
		if s.Kind == "choose_cost_target" {
			switch label(s, "cost_kind") {
			case "discard":
				return dirac.DkChoose, dirac.ChCostDiscard
			case "sacrifice":
				return dirac.DkChoose, dirac.ChCostSacrifice
			case "tap":
				return dirac.DkChoose, dirac.ChCostTap
			}
		}
		switch label(s, "purpose") {
		case "discard":
			if d.Observation.PhaseStep == "cleanup" {
				return dirac.DkChoose, dirac.ChCleanupDiscard
			}
			return dirac.DkChoose, dirac.ChDiscard
		case "sacrifice":
			return dirac.DkChoose, dirac.ChSacrifice
		case "legend_rule":
			return dirac.DkChoose, dirac.ChLegend
		}
	case "distribute":
		if label(s, "purpose") == "combat_damage" {
			return dirac.DkChoose, dirac.ChDivide
		}
	case "choose_boolean", "optional_cost", "optional_cast":
		return dirac.DkChoose, dirac.ChOptional
	}
	return dirac.DkChoose, dirac.ChNone
}

func (p *position) action(s protocol.Semantic) dirac.Action {
	src := p.ref(objectField(s, "source"))
	target := func(key string) dirac.TCode { return p.target(readField[protocol.TargetRef](s, key)) }
	makeAction := dirac.MakeAction
	switch s.Kind {
	case "pass":
		return makeAction(dirac.AkPass, 0, 0, 0)
	case "play_land":
		return makeAction(dirac.AkPlayLand, src, 0, uint8(number(s, "face")))
	case "cast_spell":
		switch label(s, "method") {
		case "flashback":
			return makeAction(dirac.AkCast, src, 0, 2)
		case "mdfc_back", "adventure", "split_right":
			return makeAction(dirac.AkCast, src, 1, 4)
		case "split_left":
			return makeAction(dirac.AkCast, src, 0, 4)
		}
		return makeAction(dirac.AkCast, src, 0, 0)
	case "activate_ability", "activate_mana_ability":
		return makeAction(dirac.AkActivate, src, 0, uint8(number(s, "ability_index")))
	case "special_action":
		switch label(s, "action") {
		case "turn_face_up":
			return makeAction(dirac.AkTurnFaceUp, src, 0, 0)
		case "plot":
			return makeAction(dirac.AkPlot, src, 0, 0)
		case "unlock_door":
			return makeAction(dirac.AkUnlock, src, 0, 0)
		}
	case "mulligan":
		if yes(s, "keep") != 0 {
			return makeAction(dirac.AkKeep, 0, 0, 0)
		}
		return makeAction(dirac.AkMulligan, 0, 0, 0)
	case "declare_attack":
		if t := target("defender"); t != dirac.NoTarget {
			return makeAction(dirac.AkAttack, p.ref(objectField(s, "attacker")), t, 0)
		}
		return makeAction(dirac.AkDone, 0, 0, 0)
	case "declare_block":
		if t := p.ref(objectField(s, "attacker")); t != dirac.NoTarget {
			return makeAction(dirac.AkBlock, p.ref(objectField(s, "blocker")), t, 0)
		}
		return makeAction(dirac.AkDone, 0, 0, 0)
	case "choose_target":
		return makeAction(dirac.AkTarget, 0, target("target"), 0)
	case "finish_target_selection":
		return makeAction(dirac.AkTarget, 0, dirac.NoTarget, 0)
	case "choose_spell_mode":
		return makeAction(dirac.AkMode, 0, 0, uint8(number(s, "mode_index")))
	case "finish_selection":
		return makeAction(dirac.AkDone, 0, 0, 0)
	case "select_object":
		return makeAction(dirac.AkChoose, target("choice"), 0, 0)
	case "choose_cost_target":
		return makeAction(dirac.AkChoose, p.ref(objectField(s, "candidate")), 0, 0)
	case "choose_boolean":
		return makeAction(dirac.AkChoose, 0, 0, yes(s, "value"))
	case "optional_cost":
		return makeAction(dirac.AkChoose, 0, 0, yes(s, "pay"))
	case "optional_cast":
		return makeAction(dirac.AkChoose, p.ref(objectField(s, "card")), 0, yes(s, "cast_it"))
	case "choose_number":
		return makeAction(dirac.AkChoose, 0, 0, uint8(number(s, "value")))
	case "choose_option":
		return makeAction(dirac.AkChoose, 0, 0, uint8(number(s, "option_index")))
	case "choose_replacement":
		return makeAction(dirac.AkChoose, p.ref(objectField(s, "replacement_source")), 0, uint8(number(s, "replacement_index")))
	case "arrange_card":
		mode := uint8(0)
		dest := label(s, "destination")
		if label(s, "purpose") == "scry" && dest == "top" || label(s, "purpose") == "surveil" && dest == "graveyard" {
			mode = 1
		}
		return makeAction(dirac.AkChoose, p.ref(objectField(s, "card")), 0, mode)
	case "order_pick":
		obj := p.ref(itemField(s))
		if label(s, "purpose") == "triggers" {
			return makeAction(dirac.AkOrder, obj, 0, 0)
		}
		return makeAction(dirac.AkChoose, obj, 0, 0)
	case "distribute":
		return makeAction(dirac.AkChoose, target("recipient"), 0, uint8(number(s, "amount")))
	}
	return makeAction(dirac.AkChoose, src, 0, 0)
}
