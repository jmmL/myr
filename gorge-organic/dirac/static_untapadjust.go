package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// StatUntapAdjust is the player keyword of Static Orb
// (`Affected$ Player | AddKeyword$ UntapAdjust:Permanent:2`) and Winter Moon
// (`UntapAdjust:Land.nonBasic:1`), lowered by kgen/lower_playerstatic.go: during each player's untap step at most
// Static.A permanents matching Static.Filter untap, and that player chooses
// which of the tapped ones stay tapped (CR 702.19e's "can't untap more than N
// permanents" family; gorge rules/untap.go untapAdjustCap and turn.go
// finishUntapStep). The static is read live from every battlefield, because
// `Affected$ Player` covers both seats, under Cond2 (the printed
// `IsPresent$ Card.Self+untapped` gate). No State bytes.

// untapCapRec is one live cap: its permanents' filter, how many may untap, and
// the static's source and controller for the filter's perspective.
type untapCapRec struct {
	filter kop.FilterID
	limit  int
	src    Slot
	ctrl   uint8
}

// DebugUntapOneCap is the mutation: only the smallest cap binds.
var DebugUntapOneCap bool

// untapAdjustCap returns the cap whose election is open: of the live caps, the
// smallest first, the first with more tapped candidates than it lets untap, and
// those candidates. Every cap binds (CR 502.3, Winter Moon beside Static Orb),
// each with an election of its own, as gorge's untapAdjustCaps.
func (s *State) untapAdjustCap(k *prep, ord []Slot) (limit int, cands []Slot, ok bool) {
	var buf [4]untapCapRec
	n := 0
	s.eachStatic(k, func(st statSrc) bool {
		a := st.a
		if a.Kind != kop.AbStatic || a.Static.Kind != kop.StatUntapAdjust || a.Static.A < 0 || !s.statCond(k, st) {
			return true
		}
		c := untapCapRec{a.Static.Filter, int(a.Static.A), st.sl, st.ctrl}
		for i := range buf[:n] {
			if buf[i].filter == c.filter && buf[i].limit == c.limit {
				return true // a second copy of the same cap
			}
		}
		if n == len(buf) {
			s.capFull(StallReplCands)
			return false
		}
		i := n
		for ; i > 0 && buf[i-1].limit > c.limit; i-- {
			buf[i] = buf[i-1]
		}
		buf[i] = c
		n++
		return true
	})
	if DebugUntapOneCap && n > 1 {
		n = 1
	}
	for _, c := range buf[:n] {
		if cands = s.untapAdjustCands(k, ord, c.filter, c.src, c.ctrl); len(cands) > c.limit {
			return c.limit, cands, true
		}
	}
	return 0, nil, false
}

// untapAdjustCands lists the tapped permanents in ord that the cap counts and
// that would untap this step. The exclusions mirror gorge's
// untapAdjustCandidates: a one-shot skip (exert / CantUntapNextStep), an
// Effect's don't-untap lock, and a stun counter that replaces the untap.
func (s *State) untapAdjustCands(k *prep, ord []Slot, filter kop.FilterID, src Slot, ctrl uint8) []Slot {
	var out []Slot
	for _, sl := range ord {
		p := &s.perms[sl]
		if p.flags&pfTapped == 0 || p.flags&pfSkipUntap != 0 {
			continue
		}
		if s.skipsUntap(k, sl) {
			continue
		}
		if p.ctrLow(int(kop.CtrStun)) > 0 && !s.untapLocked(p.obj, false) {
			continue
		}
		if filter != 0 && !s.matchPermGen(k, filter, sl, ctrl, src, layerFull) {
			continue
		}
		out = append(out, sl)
	}
	return out
}

// untapCapAsk poses the next cap pick when the board still has more tapped
// candidates than the cap lets untap. It parks the step on ctlGenAsk with
// untapSl == NoSlot (the cap marker; the per-permanent keep-tapped election
// keeps a real slot there), and returns false when the election is done.
func (s *State) untapCapAsk(k *prep, ord []Slot) bool {
	if _, _, ok := s.untapAdjustCap(k, ord); !ok {
		return false
	}
	s.g.untapOn, s.g.untapNext, s.g.untapUp = true, 0, slotMask{}
	s.g.untapSl, s.g.untapAns = NoSlot, 1
	s.g.ctlRet, s.ctl = ctlStepBegin, ctlGenAsk
	return true
}

// untapCapOptions poses one pick of the cap election: every remaining
// candidate as keep_tapped over its permanent, in battlefield order. There is
// no AkDone: the cap's count fixes the number of picks, so the last answer
// finishes the election.
func (s *State) untapCapOptions(k *prep, d *Decision) {
	d.Kind, d.Sub, d.Player = DkChoose, ChGenKeepTapped, s.active
	var ord [MaxPerm]Slot
	n := s.battlefieldOrder(s.active, s.ctrlM[s.active], ord[:], 0)
	_, cands, ok := s.untapAdjustCap(k, ord[:n])
	if !ok {
		return
	}
	for _, sl := range cands {
		d.add(MakeAction(AkChoose, TCode(s.perms[sl].obj), 0, 1))
	}
}

// untapCapAnswer records one keep-tapped pick on its permanent. The resumed
// scan consumes pfSkipUntap exactly as an exert skip does, so the keep set
// needs no State field.
func (s *State) untapCapAnswer(a Action) {
	if a.Kind() == AkChoose {
		if o := Obj(a.Source()); o != NoObj {
			if sl := s.objs[o].slot; sl != NoSlot {
				s.perms[sl].flags |= pfSkipUntap
				s.touchSl(sl)
			}
		}
	}
	s.ctl = s.g.ctlRet
}
