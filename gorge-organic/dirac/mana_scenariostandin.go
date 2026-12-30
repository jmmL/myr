package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Scenario stand-ins: the outside effects an oracle scenario applies between
// answers (rules.OracleStandIn), mirrored on the kernel by the scenario
// bridge (dirac/oracle/scenbridge.go) at the point gorge applied them. They
// are test-harness writes, never called by a game: the kernel's own play
// changes the pool and player counters only through its ops.

// StandInMana adds n mana of kind (kop.W .. kop.C) to seat p's pool, as
// gorge's ManaAdd stand-in does; it fires nothing.
func (s *State) StandInMana(p uint8, kind int, n uint8) {
	s.pl[p].pool[kind] = uint8(min(int(s.pl[p].pool[kind])+int(n), 255))
}

// StandInPlayerCounter sets seat p's player counter named kind (gorge's
// spelling: ENERGY, Experience) to n, as gorge's restated setup counter does.
// It reports false for a kind the kernel does not keep, or a table that never
// sizes it.
func (s *State) StandInPlayerCounter(p uint8, kind string, n int32) bool {
	var k int
	switch kind {
	case "ENERGY":
		k = kop.PlCtrEnergy
	case "Experience", "EXPERIENCE":
		k = kop.PlCtrExperience
	default:
		return false
	}
	c := s.plCtrPtr(p, k)
	if c == nil || n < 0 {
		return false
	}
	*c = uint8(min(n, 255))
	return true
}
