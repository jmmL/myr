package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Player notes. "Each player may exile their hand and draw cards ..." (Wheel
// of Potential) asks every player first, in AliveFrom order, and then carries
// the choice out for all who said yes: gorge notes each such player with the
// branch's label (DB$ Pump NoteCards$ Self | NoteCardsFor$ <label>), reads the
// set back as Player.NotedFor<label>, and clears it at the end of the
// resolution. One label at a time (kgen refuses a second), so the note is one
// bit per seat.

// coldNoted is the seats the resolution in progress has noted.
var coldNoted = newCold[uint8]("notedPlayers", func(g *genPrep) int {
	if g.uses.has(useNotePlayer) {
		return 1
	}
	return 0
})

// useNotePlayer: some program notes a player.
var useNotePlayer = newGenUse(func(t *kop.Table) bool {
	return cardsWith(t, func(c *kop.CardDef) bool {
		for i := range c.Abilities {
			for _, in := range c.Abilities[i].Prog {
				if in.Op == kop.OpExt && in.A.N == int16(kop.ExtNotePlayer) {
					return true
				}
			}
		}
		return false
	})
})

// DebugNoteNobody drops every note (the mutation test).
var DebugNoteNobody bool

// notePlayerExt is OpExt ExtNotePlayer.
//
//kmanifest:ext ExtNotePlayer
func (s *State) notePlayerExt(k *prep, in *kop.Instr) (ok, done bool) {
	r := coldNoted.of(s)
	if r == nil {
		return true, true
	}
	switch in.C {
	case kop.NoteSeat:
		if !DebugNoteNobody {
			r[0] |= 1 << s.g.eachPl
		}
	case kop.NoteClear:
		r[0] = 0
	case kop.NoteExileHand:
		pl := &s.pl[SeatIx(s.g.eachPl)]
		n := int(pl.handN)
		var hand [MaxHand]Obj
		copy(hand[:n], pl.hand[:n])
		for _, o := range hand[:n] {
			from := s.detach(o)
			s.placeFrom(o, kop.ZoneExile, false, from, false, false)
			s.remember(o)
		}
	}
	return true, true
}

// notedPlayers is RefNotedPlayers, from the active player on (CR 101.4).
func (s *State) notedPlayers() seatSeq {
	var out seatSeq
	r := coldNoted.of(s)
	if r == nil {
		return out
	}
	a := s.aliveFrom(s.active)
	for _, p := range a.s[:a.n] {
		if r[0]>>p&1 != 0 {
			out.add(p)
		}
	}
	return out
}
