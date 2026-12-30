package rules

import (
	"github.com/adams-shaun/gorge/engine/rules/pay"
	"github.com/adams-shaun/gorge/engine/state"
)

// addSecondSacs gives each unit of an unless census the activation that can
// follow its bare tap: a self-sacrifice that needs no {T}. An Eldrazi Spawn
// under Path of Annihilation taps for a colour and is then sacrificed for {C},
// two mana for Aether Spike's tax (CR 602.2b, 605.1a, 605.3a), as the cast
// window prices it (addCastWindowPostAlts).
func (e *Engine) addSecondSacs(p state.PlayerID, units []windowManaUnit) []windowManaUnit {
	for i := range units {
		u := &units[i]
		if len(u.Alts) < 2 {
			continue
		}
		sac, tap := -1, false
		for j, a := range u.Alts {
			switch c := e.manaAbilityCC(p, u.ID, a.Ma).Cost; {
			case sac < 0 && !c.Tap && a.Fee() == 0 && a.Life == 0 && pay.CastWindowSelfSacCost(asPayer(e), p, u.ID, c):
				sac = j
			case c.Tap && pay.PaymentPlanTapOnlyCost(c):
				tap = true
			}
		}
		if sac < 0 || !tap {
			continue
		}
		alts := append([]windowManaAlt(nil), u.Alts...)
		for j := range alts {
			c := e.manaAbilityCC(p, u.ID, alts[j].Ma).Cost
			alts[j].FreeTap = c.Tap && pay.PaymentPlanTapOnlyCost(c)
		}
		alts[sac].SelfSac = true
		u.Alts, u.Extras = alts, []windowManaAlt{alts[sac]}
	}
	return units
}
