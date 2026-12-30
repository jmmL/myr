package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// The player arm of Ext RemoveCounterAny: "remove a counter from another
// target permanent or opponent" (Etched Slith). gorge's removeCounterAny
// (effects/removecounter.go) lists the player's counter kinds; with one kind
// and no UpTo$ it removes that kind unasked, as the permanent arm does
// (CR 122.8). With more kinds (Azlask's experience beside energy) the
// controller picks one, the permanent arm's ask with the player kinds' own
// modes. A removed energy counter is energy lost (CR 107.14): the turn tally
// reads it (value_energypaid.go).

// The mode of an AkChoose for a player's counter kind, above every permanent's
// kind (kop.NumCounterKinds3).
const (
	PlrCtrEnergy     uint8 = 253
	PlrCtrPoison     uint8 = 254
	PlrCtrExperience uint8 = 255
)

var _ = [1]struct{}{}[int(kop.NumCounterKinds3)/254]

// StallPlrCtrKind: a remove-any-counter on a player holding a kind other than
// energy, poison and experience, or a choice of several counters among two or
// more kinds.
const StallPlrCtrKind = 196

func init() { stallNames[StallPlrCtrKind] = "plrctrkind" }

// rcaPlayer removes up to B counters of player p's one counter kind; false: the
// kind is asked.
func (s *State) rcaPlayer(k *prep, in *kop.Instr, p uint8) bool {
	n := s.value(k, in.B)
	if n <= 0 || p >= MaxSeats {
		return true
	}
	kinds, kn := s.plrCtrKinds(p)
	switch {
	case s.contracts(p) > 0 || s.Rad(p) > 0 || kn > 1 && n > 1:
		s.capFull(StallPlrCtrKind)
	case kn == 1:
		s.rcaPlayerTake(p, kinds[0], uint8(min(n, 255)))
	case kn > 1:
		s.res.ask, s.res.askP = raRemCtrAny, s.res.e.ctrl
		return false
	}
	return true
}

// plrCtrKinds lists the counter kinds player p has.
func (s *State) plrCtrKinds(p uint8) (kinds [3]uint8, n int) {
	add := func(kind uint8, has bool) {
		if has {
			kinds[n] = kind
			n++
		}
	}
	exp := s.plCtrPtr(p, kop.PlCtrExperience)
	add(PlrCtrEnergy, s.g.energy[p] > 0)
	add(PlrCtrPoison, s.g.poison[p] > 0)
	add(PlrCtrExperience, exp != nil && *exp > 0)
	return kinds, n
}

// rcaPlayerTake removes up to n counters of one kind from player p.
func (s *State) rcaPlayerTake(p, kind, n uint8) {
	switch kind {
	case PlrCtrEnergy:
		s.loseEnergy(p, n)
	case PlrCtrPoison:
		s.g.poison[p] -= min(s.g.poison[p], n)
	case PlrCtrExperience:
		c := s.plCtrPtr(p, kop.PlCtrExperience)
		*c -= min(*c, n)
	}
}
