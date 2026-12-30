package kgen

import (
	"reflect"
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
)

// spellCarryTriggers marks the Animate of a "When you cast this spell"
// trigger that permanently gives the spell itself triggered abilities and
// nothing else (Thief of Existence's leaves-the-battlefield trigger). The
// spell is on the stack as the trigger resolves, and the permanent it becomes
// has the abilities (CR 400.7a; gorge engine/effects/combatfx.go
// spellCarryTriggers): kop.OvSpellCarrySelf. Any other Animate of a spell
// still ends as it leaves the stack, in both engines.
func (lc *lowerCtx) spellCarryTriggers(ab *lAbility, tr *lTrigger, t cards.Trigger) {
	if tr.Event != "SpellCast" || strings.TrimSpace(t.Params["ValidCard"]) != "Card.Self" {
		return
	}
	for i := range ab.Prog {
		in := &ab.Prog[i]
		if in.Op != "Override" || in.Obj.Kind != rSelf || in.CS != "Permanent" || in.C < 0 || in.C >= len(lc.out.overrides) {
			continue
		}
		o := lc.out.overrides[in.C]
		if len(o.GrantAbility) == 0 || !reflect.DeepEqual(o, &lOverride{GrantAbility: o.GrantAbility}) {
			continue
		}
		trig := true
		for _, g := range o.GrantAbility {
			trig = trig && lc.out.Abilities[g].Kind == akTriggered
		}
		if trig {
			in.CS = "Permanent|spellCarrySelf"
		}
	}
}
