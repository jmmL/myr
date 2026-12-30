package kgen

// pipDoubleMana: a is "{c}, {T}[, Exert this]: Add N mana of one fixed WUBRG
// colour", N at least two (Arena of Glory's "{R}, {T}, Exert this land: Add
// {R}{R}"), beside a plain unrestricted one-colour {T} first ability.
//
// gorge's census lists the first ability and leaves this one a relaxable
// once-only gap whose fee the relaxed proof charges as one generic
// (paymentPlanRelaxedAlternatives); its prefix search pays the pip from the
// floating pool. The kernel plays it as a pip-fee filter
// (kop.PipDoubleManaAb, dirac mana_filterpip.go).
func pipDoubleMana(first, a *lAbility) bool {
	c, m := &a.Cost, a.Mana
	if c.Mana.Generic != 0 || c.Mana.C != 0 || c.Mana.X || c.Mana.XX || c.Mana.XXX || c.Mana.None || c.Mana.Snow != 0 || c.Mana.XColor != 0 ||
		len(c.Mana.Hybrid) != 0 || len(c.Mana.Twobrid) != 0 || len(c.Mana.Phyrexian) != 0 {
		return false
	}
	pips := 0
	for _, n := range c.Mana.Pips {
		pips += n
	}
	b := *a
	b.Cost.Mana, b.Cost.Exert = manaCost{}, false
	if pips != 1 || !plainTapMana(&b, false) || m.Choice || m.Each || m.Restrict != nil || m.RestrictAb != nil || m.NonSpell || m.Deferred ||
		m.Split != nil || m.Rider != 0 || m.Amount.Kind != vConst || m.Amount.N < 2 || len(m.Colors) != 1 || m.Colors == "C" {
		return false
	}
	return plainTapMana(first, false) && unrestrictedOne(first) && len(first.Mana.Colors) == 1 && !first.Mana.Choice
}
