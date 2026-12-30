package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// A card that two or more once-per-turn may-play permissions cover (an
// artifact creature under Muldrotha; a creature under Muldrotha and Karador)
// is cast through the one its controller chooses (CR 601.3; Muldrotha's "if a
// card has multiple permanent types, choose one as you play it"). gorge lists
// one option per permission (rules mayplay.go mayPlayPermissions); the kernel
// lists one cast action per permission, told apart by the target byte.

// mayTypedTgt is the target byte of the cast through the card's first
// permission; the i-th carries mayTypedTgt+i. The range is clear of the other
// cast markers (castAltIdxTgt 0x10.., kickRouteTgt 0x80.., mayAltTgt 0xc0..).
const (
	mayTypedTgt = 0x40
	mayTypedMax = 8
)

// FeatMayTypedCast returns which permission a cast action's target byte
// names.
func FeatMayTypedCast(t uint8) (i int, ok bool) {
	if t < mayTypedTgt || t >= mayTypedTgt+mayTypedMax {
		return 0, false
	}
	return int(t - mayTypedTgt), true
}

// anyPermission is a without the once-per-turn permission it is cast through.
func (a Action) anyPermission() Action {
	if a.Kind() == AkCast && a.Target() >= mayTypedTgt && a.Target() < mayTypedTgt+mayTypedMax {
		return MakeAction(AkCast, a.Source(), 0, a.Mode())
	}
	return a
}

// mayTypedList fills out with the permissions p chooses between to cast o, in
// gorge's order (mayPlayPermissions: the card's own static, then the
// battlefield's in zone order; a permanent's own in script order) and returns
// how many: 0 when an unlimited one covers it, which spends nothing.
func (s *State) mayTypedList(k *prep, p uint8, o Obj, out *[mayTypedMax]statSrc) int {
	if s.mayPlayFolds(k, p, o) {
		return 0
	}
	n := 0
	var order [MaxPerm]Slot
	no := s.battlefieldOrder(p, s.ctrlM[SeatIx(p)].and(s.occ), order[:], 0)
	rank := func(st statSrc) int {
		for i, sl := range order[:no] {
			if sl == st.sl {
				return i
			}
		}
		return -1 // no permanent: the card's own static
	}
	var ranks [mayTypedMax]int
	s.mayPlayStatics(k, p, o, func(st statSrc) bool {
		if !s.mayTypedStatic(k, p, o, st) {
			return true
		}
		r, i := rank(st), n
		for ; i > 0 && ranks[i-1] > r; i-- {
			out[i], ranks[i] = out[i-1], ranks[i-1]
		}
		out[i], ranks[i] = st, r
		n++
		return n < mayTypedMax
	})
	return n
}

// mayTypedStatic: st is a once-per-turn permission p could cast o through,
// with no price of its own.
func (s *State) mayTypedStatic(k *prep, p uint8, o Obj, st statSrc) bool {
	fl := st.a.Static.StFlags
	return !s.mayWaivesOnly(st, o) && fl&kop.StOncePerTurn != 0 && fl&(kop.StRemove6Counters|kop.StMayPayLife) == 0 &&
		!(k.gen.anyMayRaise && !s.mayRaiseOK(k, p, o))
}

// fanMayTyped replaces each may-play cast of o offered from index n0 on by
// one per permission, when there are two or more. A cast another static makes
// free (Weftwalking) still spends one of them.
func (s *State) fanMayTyped(k *prep, d *Decision, n0 int, p uint8, o Obj) {
	var list [mayTypedMax]statSrc
	n := s.mayTypedList(k, p, o, &list)
	if n < 2 {
		return
	}
	for i, end := n0, int(d.N); i < end; i++ {
		a := d.Options[i]
		if a.Kind() != AkCast || a.Target() != 0 || a.Mode()&^castFree != castMayPlay {
			continue
		}
		d.Options[i] = MakeAction(AkCast, a.Source(), mayTypedTgt, a.Mode())
		for j := 1; j < n; j++ {
			d.add(MakeAction(AkCast, a.Source(), TCode(mayTypedTgt+j), a.Mode()))
		}
	}
}
