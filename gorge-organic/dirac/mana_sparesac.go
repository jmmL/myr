package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// tapSparingSac pays, on the play surfaces (Config.PlanFees), the mana left beside the announced convoke or improvise taps
// (hidden) with a whole plan that sacrifices nothing, and reports whether it did. The window the lockstep shares with gorge
// takes sources in battlefield order, so a Treasure that entered before the lands was sacrificed for mana they make (Kappa
// Cannoneer's {5}{U} beside six Islands; CR 601.2g, 702.126a); so it pays an announced {X}, which that window pays too
// (Nyxborn Hydra beside an Eldrazi Spawn; hidden is empty). With no such plan, or one whose damage kills the player (Barbarian
// Ring at 1 life), it taps nothing and the window pays.
//
//go:noinline
func (s *State) tapSparingSac(k *prep, e *stackEntry, cost *kop.ManaCost, hidden slotMask, anyColor bool) bool {
	if !s.planFees() || s.bld().pipN != 0 || !s.sacOnlyLive(k) {
		return false
	}
	defer s.hideAnnounced(e.ctrl, hidden)()
	pk := planner{dry: true, try: true}
	s.tapForPK(k, e.ctrl, cost, int(e.x), e.obj, false, anyColor, &pk)
	if pk.needT != 0 && !pk.found || plannerConsumesSac(&pk) {
		return false
	}
	t := s.fork()
	dies := t.tapForTry(k, e.ctrl, cost, int(e.x), e.obj, anyColor) && t.pl[SeatIx(e.ctrl)].life <= 0
	s.unfork()
	return !dies && s.tapForTry(k, e.ctrl, cost, int(e.x), e.obj, anyColor)
}

// tapForTryBeside is tapForTry for what the announced convoke or improvise taps (hidden) leave: a permanent tapped for the
// one makes no mana as well (Worn Powerstone under Kappa Cannoneer; CR 702.51a, 702.126a).
func (s *State) tapForTryBeside(k *prep, e *stackEntry, cost *kop.ManaCost, hidden slotMask, anyColor bool) bool {
	defer s.hideAnnounced(e.ctrl, hidden)()
	return s.tapForTry(k, e.ctrl, cost, int(e.x), e.obj, anyColor)
}

// tapForShortWindow pays by a whole plan (tapForTryBeside) what the window would leave unpaid, pay with the player's last life or pay
// with more permanents sacrificed, on the play surfaces (Config.PlanFees). The window answers each source with its first owed colour: a
// Treasure before a Mountain makes the {R} of Writhing Chrysalis's {R}{G}, and then nothing makes the {G} (CR 601.2g). It taps nothing
// where the window does as well or stops for a question.
//
//go:noinline
func (s *State) tapForShortWindow(k *prep, e *stackEntry, cost, full *kop.ManaCost, hidden slotMask, anyColor bool) bool {
	if !s.planFees() {
		return false
	}
	si, had := SeatIx(e.ctrl), s.fieldM(e.ctrl).count()
	t := s.fork()
	c := *cost
	ok, _ := t.windowTapUseful(k, e.ctrl, &c, full, true, anyColor, t.bld().pipN == 0, false)
	ok = ok || t.winPaused()
	gone, dies := had-t.fieldM(e.ctrl).count(), t.pl[si].life <= 0
	s.unfork()
	if ok && (gone > 0 || dies) {
		t = s.fork()
		ok = !t.tapForTryBeside(k, e, cost, hidden, anyColor) || t.pl[si].life <= 0 || !dies && had-t.fieldM(e.ctrl).count() >= gone
		s.unfork()
	}
	return !ok && s.tapForTryBeside(k, e, cost, hidden, anyColor)
}

// hideAnnounced takes hidden out of the control mask the planner reads, until the returned func puts it back.
func (s *State) hideAnnounced(p uint8, hidden slotMask) func() {
	si := SeatIx(p)
	ctrl := s.ctrlM[si]
	s.ctrlM[si] = ctrl.andNot(hidden)
	return func() { s.ctrlM[si] = s.ctrlM[si].or(ctrl.andNot(ctrl.andNot(hidden))) }
}
