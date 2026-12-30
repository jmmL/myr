package oracle

import (
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/rules"
)

// mayTypedOrdinal is o's place among the may-play casts gorge lists for its
// card one per permission (rules mayplay.go mayPlayPermissions); ok only when
// there are two or more and no untyped one, the shape the kernel fans out
// (dirac/cast_maytyped.go).
func mayTypedOrdinal(d *decision.Decision, o *decision.Option) (i int, ok bool) {
	if o.Mode != "mayplay" || o.MayPlayPerm == "" || o.AltCostIndex != 0 || o.KickRoute != "" {
		return 0, false
	}
	n := 0
	for k := range d.Options {
		p := &d.Options[k]
		if p.Kind != "cast" || p.Obj != o.Obj || p.Mode != "mayplay" || p.AltCostIndex != 0 || p.KickRoute != "" {
			continue
		}
		if p.MayPlayPerm == "" {
			return 0, false
		}
		if p.Index == o.Index {
			i = n
		}
		n++
	}
	return i, n >= 2
}

// mayTypedPotential is mayTypedOrdinal over gorge's potential plays: all[at]'s
// place among the typed may-play casts of its card.
func mayTypedPotential(all []rules.PotentialPlan, at int) (i int, ok bool) {
	o := all[at]
	if o.Action.Mode != "mayplay" || o.MayPlayPerm == "" || o.Action.AltCostIndex != 0 || o.Action.KickRoute != "" {
		return 0, false
	}
	n := 0
	for k := range all {
		p := &all[k]
		if p.Action.Kind != "cast" || p.Action.Obj != o.Action.Obj || p.Action.Mode != "mayplay" || p.Action.AltCostIndex != 0 || p.Action.KickRoute != "" {
			continue
		}
		if p.MayPlayPerm == "" {
			return 0, false
		}
		if k == at {
			i = n
		}
		n++
	}
	return i, n >= 2
}
