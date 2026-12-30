package dirac

// The energy a player paid or lost this turn: gorge's
// Count$CountersRemovedThisTurn ENERGY <player> (rules host_turn_ledger.go)
// sums every negative energy PlayerCounterChange since the last TurnChange,
// a payment and a loss alike (CR 122.1, 107.14). Izzet Generatorium's
// "Activate only if you've paid or lost four or more {E} this turn" reads
// it (kop.ExCountersRemovedThisTurn). The tally is player.enPaid, cleared
// at each turn change (turn.go).

// loseEnergy removes up to n of p's energy and tallies what left.
func (s *State) loseEnergy(p uint8, n uint8) {
	d := min(s.g.energy[p], n)
	s.g.energy[p] -= d
	s.pl[p].enPaid = uint8(min(int(s.pl[p].enPaid)+int(d), 255))
}
