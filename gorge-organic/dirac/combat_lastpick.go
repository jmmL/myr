package dirac

// LastDeclaredPick (exp 267: the private module's canonical combat order; read-only) reports the largest pick served
// so far in the combat declaration in progress. In an attackers declaration a pick is an attacker chosen in it (the
// must-attack attackers declared before the ask do not count) and src is the largest such attacker. In a blockers
// declaration a pick is a (blocker, attacker) pair chosen in it (an earlier defender's blocks do not count) and
// (src, tgt) is the largest pair in (blocker, attacker) order. ok is false outside a declaration and before its
// first pick.
func (s *State) LastDeclaredPick() (src, tgt Obj, ok bool) {
	switch {
	case s.scrAtkLive():
		pose := s.atkArm().poseMask
		for x := s.occ; x.any(); x = x.rest() {
			sl := x.first()
			if s.perms[sl].flags&pfAttacking != 0 && !pose.has(sl) {
				if o := Obj(s.perms[sl].obj); !ok || o > src {
					src, ok = o, true
				}
			}
		}
	case s.scrBlkLive():
		pose := s.blkArm().poseMask
		for x := s.occ; x.any(); x = x.rest() {
			b := x.first()
			if s.perms[b].flags&pfBlocking == 0 || pose.has(b) {
				continue
			}
			ob := Obj(s.perms[b].obj)
			for y := s.occ; y.any(); y = y.rest() {
				a := y.first()
				if s.perms[a].flags&pfAttacking == 0 || !s.blocks(b, a) {
					continue
				}
				if oa := Obj(s.perms[a].obj); !ok || ob > src || ob == src && oa > tgt {
					src, tgt, ok = ob, oa, true
				}
			}
		}
	}
	return
}
