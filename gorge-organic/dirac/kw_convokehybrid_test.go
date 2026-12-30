package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// thrasherExile is a game with board, all of it untapped, and card in exile
// for its owner to play, as Party Thrasher leaves it.
func thrasherExile(t *testing.T, cfg Config, board []string, card string, life int) (*State, map[string]CardID, Obj) {
	t.Helper()
	sc, id := offerScen(t, cfg, board, []string{card}, nil)
	s := sc.s
	s.pl[0].life = int16(life)
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		s.perms[m.first()].flags &^= pfTapped
	}
	o := sc.obj(id[card], 0)
	s.place(o, kop.ZoneExile, false)
	*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0, turn: mayWord(s.turn)}
	s.g.nmay++
	return s, id, o
}

// convokeHybridLines casts card from exile on board, where Party Thrasher
// gives a noncreature spell convoke, and plays every line of answers. It
// reports whether the cast is offered, and how many lines complete it and how
// many are taken back.
func convokeHybridLines(t *testing.T, cfg Config, board []string, card string, life int) (offered bool, done, back int) {
	t.Helper()
	cfg.NoElide = true
	s, _, o := thrasherExile(t, cfg, append([]string{"Party Thrasher"}, board...), card, life)
	var walk func(s *State, a Action)
	walk = func(s *State, a Action) {
		w := new(State)
		w.CopyFrom(s)
		w.Apply(a)
		var d Decision
		w.StepInto(&d)
		switch {
		case d.Kind != DkNone && d.Kind != DkPriority:
			for _, b := range d.Options[:d.N] {
				walk(w, b)
			}
		case w.undos != s.undos:
			back++
		default:
			done++
		}
	}
	var d Decision
	s.StepInto(&d)
	for _, a := range d.Options[:d.N] {
		if a.Kind() == AkCast && Obj(a.Source()) == o {
			offered = true
			walk(s, a)
		}
	}
	return offered, done, back
}

// TestConvokePaysHybridPips: a creature tapped for convoke pays for one mana of
// its colour, and so for a hybrid pip with that colour (CR 702.51a, 107.4e).
func TestConvokePaysHybridPips(t *testing.T) {
	const krrik = "K'rrik, Son of Yawgmoth"
	for _, tc := range []struct {
		name  string
		board []string
		card  string
		life  int
		want  bool
	}{
		{"a green creature for {B/G}", []string{"Nyxborn Hydra"}, "Revitalizing Repast", 20, true},
		{"a black creature for {B/G}", []string{"Accursed Marauder"}, "Revitalizing Repast", 20, true},
		{"a white creature for {B/G}", []string{"Savannah Lions"}, "Revitalizing Repast", 20, false},
		{"no other creature (Party Thrasher is red)", nil, "Revitalizing Repast", 20, false},
		{"two creatures for {1}{R/W}", []string{"Savannah Lions"}, "Legion Leadership", 20, true},
		{"{3}{W/U}{W/U}: a white creature and an Island pay the pips", []string{"Savannah Lions", "Island", "Accursed Marauder", "Forest"}, "Suppression Ray", 20, true},
		{"{3}{W/U}{W/U}: only one white or blue source", []string{"Savannah Lions", "Swamp", "Accursed Marauder", "Forest"}, "Suppression Ray", 20, false},
		{"a Forest for {B/G}", []string{"Forest"}, "Revitalizing Repast", 20, true}, {"K'rrik at 1 life: a black creature for {B/G}", []string{krrik}, "Revitalizing Repast", 1, true},
		{"K'rrik at 1 life: a green creature for {B/G}", []string{krrik, "Nyxborn Hydra"}, "Revitalizing Repast", 1, true},
		{"K'rrik at 1 life: {2}{B}", []string{krrik, "Savannah Lions"}, "Mindless Conscription", 1, true},
		{"K'rrik at 1 life: {2}{B}, a creature short", []string{krrik}, "Mindless Conscription", 1, false},
		{"K'rrik at 1 life: {1}{G/W}{G/W}", []string{krrik, "Savannah Lions", "Savannah Lions", "Forest"}, "Glasswing Grace", 1, true},
	} {
		for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
			if len(tc.board) != 0 && tc.board[0] == krrik && cfg.OfferAll == 0 {
				continue // the bots' menu only (convokablePips)
			}
			offered, done, back := convokeHybridLines(t, cfg, tc.board, tc.card, tc.life)
			if offered != tc.want || offered && (done == 0 || back != 0) {
				t.Errorf("%s (offerAll %d): offered %v, %d lines complete and %d taken back; want offered %v, none taken back", tc.name, cfg.OfferAll, offered, done, back, tc.want)
			}
		}
		if DebugSolver {
			continue // the switches are the old way's
		}
		if tc.name == "a black creature for {B/G}" {
			DebugConvokeNoHybrid = true
			if offered, _, _ := convokeHybridLines(t, PlayAllConfig(), tc.board, tc.card, tc.life); offered {
				t.Errorf("%s: offered with the switch off", tc.name)
			}
			DebugConvokeNoHybrid = false
		}
		if tc.name == "K'rrik at 1 life: {2}{B}" {
			DebugConvokeNoPhyrexian = true
			if offered, done, _ := convokeHybridLines(t, PlayAllConfig(), tc.board, tc.card, tc.life); offered && done != 0 {
				t.Errorf("%s: %d lines complete it with the switch off", tc.name, done)
			}
			DebugConvokeNoPhyrexian = false
		}
	}
}
