package dirac

// An as-enters copy beside other replacements over the same entry (Copycrook
// entering under two Authorities of the Consuls). CR 616.1c applies the copy
// first, so nothing is asked about it; the others apply after it in scan order
// while they commute (gorge replacement_updated.go, soleEntryCopy). A rest
// that does not commute is gorge's order ask with the permanent already in,
// which is not modelled: it stalls (StallEntryOrder).

// cloneEntryComp lists the replacements competing over the entry of the
// resolving permanent spell o, in gorge's scan order: the other permanents'
// matching enter replacements, then the entrant's own line (which follows its
// owner's battlefield when it enters from the stack). Only entryComp's
// other-source scan is reused: it does not add an entrant whose own body is
// neither a tap nor an untap, so the clone is appended here. over: more than
// eight candidates.
func (s *State) cloneEntryComp(k *prep, o Obj, ctrl uint8) entComp {
	c, _ := s.entryComp(k, o, ctrl, NoSlot, false)
	for i := uint8(0); i < c.n; i++ {
		if c.cand[i] == o {
			return c
		}
	}
	c.add(o, entClsOther)
	return c
}

// restCommutes mirrors gorge's updatedReplacementsCommute over the candidates
// in rest: counter-only bodies, taps and untaps commute unless a tap meets an
// untap, and any other body (the copy) commutes with nothing.
func (c *entComp) restCommutes(rest uint8) bool {
	var tap, untap bool
	for i := uint8(0); i < c.n; i++ {
		b := uint8(1) << i
		switch {
		case rest&b == 0 || c.inert&b != 0:
		case c.tap&b != 0:
			tap = true
		case c.untap&b != 0:
			untap = true
		default:
			return false
		}
	}
	return !(tap && untap)
}

// cloneCopyFirst settles the order of the replacements over the entry of the
// permanent o, which ctrl is about to put onto the battlefield as a copy: the
// copy is named first (CR 616.1c). It reports a stall.
func (s *State) cloneCopyFirst(k *prep, o Obj, ctrl uint8) bool {
	p := &s.g.pre
	if k.gen == nil || p.obj != o || p.ordSet || s.cloneOp(k, s.objs[o].card) == nil {
		return false
	}
	c := s.cloneEntryComp(k, o, ctrl)
	if c.over {
		s.stall(StallReplCands) // never truncate the candidates
		return true
	}
	if c.n < 2 {
		return false
	}
	var rest uint8
	for i := uint8(0); i < c.n; i++ {
		if c.cand[i] != o {
			rest |= 1 << i
		}
	}
	if !c.restCommutes(rest) {
		s.stall(StallEntryOrder)
		return true
	}
	p.ordPick[0], p.ordN, p.ordSet = o, 1, true
	return false
}

// cloneElected reports that the copy election of the cast or played o is
// answered and the entry is next.
func (s *State) cloneElected(o Obj) bool {
	p := &s.g.pre
	return p.state == 2 && p.kind == akClone && p.obj == o
}

// cloneEntryCtrl is the controller of the entering copy.
func (s *State) cloneEntryCtrl() uint8 {
	if s.res.ask == raGenRetChoice {
		return s.res.askP // a returning clone's controller (copy_cloneenter.go)
	}
	if s.g.pre.land {
		return s.preLandSeat() // a played land (Vesuva): its player, no spell on the stack
	}
	return s.stack[s.sp-1].ctrl
}

// runEntryOrdered applies the entering permanent's own enters programs and the
// other permanents' enter replacements with the named sources first (the copy,
// CR 616.1c), then every other source.
// The others are matched against the permanent as it stands after the copy
// (CR 616.1f): a copy of a noncreature Vehicle takes no creature's tap, and
// Thunderous Velocipede reads the mana value it has as the copy.
func (s *State) runEntryOrdered(k *prep, sl Slot, o Obj, cid CardID, ctrl, face uint8, g *genPrep) {
	rest := s.statM
	own := false
	for _, src := range s.g.pre.ordPick[:s.g.pre.ordN] {
		if src == o {
			s.runOwnEnterPrograms(k, sl, o, cid, ctrl, face)
			own = true
			continue
		}
		at := s.objs[src].slot
		s.runOthersEnterPrograms(k, sl, g, slotBit(at))
		rest = rest.without(at)
	}
	s.runOthersEnterPrograms(k, sl, g, rest)
	if !own {
		s.runOwnEnterPrograms(k, sl, o, cid, ctrl, face)
	}
}
