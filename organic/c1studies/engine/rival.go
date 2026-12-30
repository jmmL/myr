package organic

import (
	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
	"os"
	"slices"
)

// Deliberately narrow: only known removal spells, from the acting hand.
func studyRemoval(sl *slot, a dirac.Action) bool {
	if a.Kind() != dirac.AkCast {
		return false
	}
	name := sl.m.tbl.CardName(kop.CardID(sl.s.ObjCard(dirac.Obj(a.Source()))))
	switch name {
	case "Murder", "Bake into a Pie", "Hero's Downfall", "Stab", "Burst Lightning", "Galvanic Discharge", "Thraben Charm", "Unholy Heat", "Fanged Flames", "Swords to Plowshares", "Abrade", "Lightning Strike":
		return true
	}
	return false
}

func (e *Env) studyRivalPick(sl *slot, i int) dirac.Action {
	d, st := &sl.d, sl.fork.study
	m := sl.seatModel(d.Player)
	normal := func() dirac.Action { return sl.mseat[m].pick(sl) }
	if m != 0 || st.Changed || d.N < 2 {
		return normal()
	}
	rule, arm := os.Getenv("C1_RULE"), os.Getenv("C1_ARM")
	if rule == "attack" && d.Kind != dirac.DkAttackers || rule == "block" && d.Kind != dirac.DkBlockers || rule == "wait" && d.Kind != dirac.DkPriority {
		return normal()
	}
	if rule == "wait" && !slices.ContainsFunc(d.Options[:d.N], func(a dirac.Action) bool { return studyRemoval(sl, a) }) {
		return normal()
	}
	plans, err := studyPlans(sl, i, m, 24)
	if err != nil || len(plans) < 3 || plans[0].Prob-plans[1].Prob > .15 {
		return normal()
	}
	orig, ok := studyNormalPlan(sl, i, m)
	if !ok || rule == "wait" && !studyRemoval(sl, orig.Actions[0]) {
		return normal()
	}
	var alt []studyPlan
	best, bv := -1, -1
	for _, p := range plans {
		if p.ID == orig.ID {
			continue
		}
		alt = append(alt, p)
		v := p.AttackPower
		if rule == "block" {
			if !p.PublicOK {
				continue
			}
			v = p.SurvivorPower
		}
		if rule == "wait" && p.Actions[0].Kind() != dirac.AkPass {
			continue
		}
		if best < 0 || v > bv || v == bv && p.ID < alt[best].ID {
			best = len(alt) - 1
			bv = v
		}
	}
	if best < 0 {
		return normal()
	}
	if !studyVerifyPlans(sl, i, m, 24, plans) {
		panic("rival: hidden-state dependence")
	}
	st.Changed = true
	choice := alt[best]
	if arm == "random" {
		choice = alt[splitmix(sl.gameSeed^0x233123)%uint64(len(alt))]
	}
	if arm == "usual" {
		choice = orig
	}
	e.fork268.write(map[string]any{"rival": true, "deal": sl.deal, "step": sl.steps, "default": orig.ID, "chosen": choice.ID, "rule": rule})
	// Consume the ordinary first choice on all paths to preserve matched randomness.
	a := normal()
	if a != orig.Actions[0] {
		panic("rival replay drift")
	}
	if arm == "usual" {
		return a
	}
	sl.mseat[m].queue = nil
	return studyQueue(sl, choice)
}
