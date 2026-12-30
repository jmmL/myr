package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Glimpse the Impossible's end-step trigger (kop.DpManyIfExiled; kgen
// lower_delayedsetgrave.go): the DpMany program over the dug set, fired only
// while at least one carried object is still the same object in exile (gorge
// PresentZone$ Exile | IsPresent$ Card.IsTriggerRemembered, an intervening-if:
// with none left the trigger never fires, CR 603.4). Its body is the
// many-object return to the graveyard (returnDelayedMany), whose moved cards
// stay remembered for the token count. The gate rides the record's count bits
// (dpCountMask), which only DpGroup reads.

const dpManyGated uint8 = 3

// delayManyIfExiled registers the gated program; an empty set registers
// nothing (the trigger could never fire).
func (s *State) delayManyIfExiled(e *stackEntry, in *kop.Instr) {
	if s.g.nrem == 0 {
		return
	}
	n0 := s.g.ndp
	s.delayMany(e, in)
	if s.g.ndp > n0 {
		d := &s.g.dp[s.g.ndp-1]
		d.n = d.n&^dpCountMask | dpManyGated
	}
}

// dpManyAnyExiled reports whether some object of many-object program d is
// still the object it registered, in exile.
func (s *State) dpManyAnyExiled(d *dprog) bool {
	for i := range d.objs {
		if o := s.dpManyObj(d, i); o != NoObj && s.objs[o].zone == kop.ZoneExile {
			return true
		}
	}
	return false
}

// keepMovedToGrave narrows the remembered set to the carried objects the
// body moved (a new version since registration): the body's RememberChanged$
// + ForgetOtherRemembered$. A move a replacement sent elsewhere (exile instead
// of the graveyard: Necrodominance) never happened (CR 614.6) and does not
// count (gorge countsAsMoved).
func (s *State) keepMovedToGrave() {
	e := &s.res.e
	n := uint8(0)
	for i := uint8(0); i < s.g.nrem; i++ {
		o := s.g.rem[i]
		for j := 0; j < 4; j++ {
			if c, ver := e.dpManyCarrier(j); c == o && s.objs[o].ver != ver && s.objs[o].zone == kop.ZoneGraveyard {
				s.g.rem[n] = o
				n++
				break
			}
		}
	}
	s.g.nrem, s.g.remCnt = n, 0
}
