package pay

import (
	"slices"

	"github.com/adams-shaun/gorge/engine/state"
)

// SacUses is what a sequence of mana activations sacrifices: the sources that
// sacrifice themselves (WindowAlt.SelfSac) and, for each activation that
// sacrifices another permanent (WindowAlt.SacOther), the permanents it may
// take. One permanent is sacrificed once (CR 701.21a), so two Phyrexian Towers
// beside one creature make one {B}{B}, and an Eldrazi Spawn sacrificed for its
// own {C} is no victim.
type SacUses struct {
	gone    []state.ObjID
	victims [][]state.ObjID
}

// Push adds the activation of unit's alternative a; false (nothing added) when the
// sacrifices could not all be made. A used source stays a victim: it is tapped
// first and sacrificed after.
func (u *SacUses) Push(unit *WindowUnit, a WindowAlt) bool {
	switch {
	case a.SacOther:
		u.victims = append(u.victims, unit.Victims)
	case a.SelfSac:
		u.gone = append(u.gone, unit.ID)
	default:
		return true
	}
	if len(u.victims) != 0 && !u.assignable() {
		u.Pop(a)
		return false
	}
	return true
}

// Pop takes the last pushed activation, a, back.
func (u *SacUses) Pop(a WindowAlt) {
	switch {
	case a.SacOther:
		u.victims = u.victims[:len(u.victims)-1]
	case a.SelfSac:
		u.gone = u.gone[:len(u.gone)-1]
	}
}

// assignable reports whether each activation can sacrifice a permanent of its
// own (a bipartite matching by augmenting paths).
func (u *SacUses) assignable() bool {
	owner := make(map[state.ObjID]int, len(u.victims)) // looked up by id only, never ranged
	var give func(i int, seen []state.ObjID) ([]state.ObjID, bool)
	give = func(i int, seen []state.ObjID) ([]state.ObjID, bool) {
		for _, v := range u.victims[i] {
			if slices.Contains(u.gone, v) || slices.Contains(seen, v) {
				continue
			}
			seen = append(seen, v)
			j, taken := owner[v]
			if taken {
				if seen, taken = give(j, seen); !taken {
					continue
				}
			}
			owner[v] = i
			return seen, true
		}
		return seen, false
	}
	for i := range u.victims {
		if _, ok := give(i, nil); !ok {
			return false
		}
	}
	return true
}
