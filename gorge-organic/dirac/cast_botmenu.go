package dirac

// BotMenu puts the state on the settings the trained bots play with (organic's
// all_options and keep_hand): PlayConfig's surface, every play offered to every
// seat (Config.OfferAll), payments that keep hand cards castable
// (Config.KeepHand) and offered fees that are always paid (Config.PlanFees). It also poses single-option decisions, so that a play
// begun on the state stops at the next priority. For a fork of a lockstep
// state (oracle.BotMenuCheck).
func (s *State) BotMenu() {
	s.cfg &^= cfgGorgeAltAdd | cfgGorgeAutopay
	s.cfg |= cfgNoElide | cfgGorgeLowering
	s.offerM = 1<<MaxSeats - 1
	if DebugSolver {
		s.g.solveM = s.offerM
	}
	if DebugSacMana {
		s.g.solveM |= (1<<MaxSeats - 1) << MaxSeats
	}
	if DebugSacTreasure {
		s.g.priAsk |= (1<<MaxSeats - 1) << 1
	}
	s.keepM = 1<<MaxSeats - 1
	s.SetPlanFees(true)
}

// PlainMenu is BotMenu's counterpart with the lockstep's own offers and
// payments: only the single-option decisions are posed.
func (s *State) PlainMenu() {
	s.cfg |= cfgNoElide
	s.offerM, s.keepM = 0, 0
	s.SetPlanFees(false)
}

// ClearHeld forgets which cards a reversed play held back, and Held reports
// whether o's play was reversed since.
func (s *State) ClearHeld() {
	for i := 0; i < int(s.nobj); i++ {
		s.objs[i].of &^= ofAbort1 | ofHeld
	}
}

// Held reports whether o's play was reversed since ClearHeld.
func (s *State) Held(o Obj) bool { return o != NoObj && s.objs[o].of&(ofAbort1|ofHeld) != 0 }

// HeldOut reports whether o is held out of the menu now: its play was undone
// twice in a row and nothing has happened since.
func (s *State) HeldOut(o Obj) bool { return o != NoObj && s.castHeldOut(o) }
