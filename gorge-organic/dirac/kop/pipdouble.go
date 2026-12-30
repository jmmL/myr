package kop

// PipDoubleManaAb reports whether a is "{c}, {T}[, Exert this]: Add N mana of
// one fixed colour", N at least two and unrestricted (Arena of Glory's "{R},
// {T}, Exert this land: Add {R}{R}"), and the fee's colour. It is a later mana
// ability beside a plain {T} one: gorge's planner census leaves it a paid gap
// (kernel mana_filterpip.go). An exert is no Flags bit; the kernel pays it as
// the ability is applied (filtDo).
func PipDoubleManaAb(a *Ability) (col int, ok bool) {
	if a.Cost.Flags != CostTap || a.AFlags != 0 || a.ManaN < 2 || a.ManaEach || a.ManaRider != 0 || a.ManaDeferred ||
		a.ManaColors&^ColAny != 0 || a.ManaColors&(a.ManaColors-1) != 0 {
		return 0, false
	}
	return PipFeeManaAb(a)
}

// HasteFilterCard reports whether cd's haste-rider mana (ManaHasteValid) comes
// from such an ability: its plain {T} ability's mana then carries no rider.
func HasteFilterCard(cd *CardDef) bool {
	for i := range cd.Abilities {
		if a := &cd.Abilities[i]; a.Kind == AbMana && a.ManaHasteValid != 0 {
			_, ok := PipDoubleManaAb(a)
			return ok
		}
	}
	return false
}
