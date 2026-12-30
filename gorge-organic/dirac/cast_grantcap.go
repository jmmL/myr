package dirac

// cappedScriptWalk is priorityOptions' script walk behind grantCap's cap: the
// plays the grant search refused within gorge's budget, which scriptOffers
// must not price again. Only a table with a grant search, on a walk with no
// availX mode, builds the cap; every other priority walks with a nil cap (an
// empty one: scriptOfferDrops), so it does not clear a Decision it never
// fills. The cap lives on this frame: prep is the table's shared, read-only
// value, so it holds no per-call scratch.
func (s *State) cappedScriptWalk(k *prep, d *Decision, p uint8, sorc bool) {
	if len(k.gen.grantPC) == 0 || s.g.availX != 0 {
		s.scriptWalk(k, d, nil, p, sorc)
		return
	}
	var capSpent, was Decision
	kept := s.planFees() && !DebugNoTapFit
	if kept {
		was.N = uint16(copy(was.Options[:], d.Options[:d.N]))
	}
	s.grantCap(k, d, p, &capSpent)
	s.scriptWalk(k, d, &capSpent, p, sorc)
	if kept {
		s.keepCompletable(d, &was, p)
	}
}

// keepCompletable puts back the casts of was that the walk took out of d and that a payment completes. gorge's budgeted search,
// which the walk mirrors, prices no convoke credit and gives some plays up: a kicked Orim's Chant that Serra Angel convokes for and
// an Eldrazi Spawn under Path of Annihilation makes {W} for.
//
//go:noinline
func (s *State) keepCompletable(d, was *Decision, p uint8) {
	var w *State
	for _, a := range was.Options[:was.N] {
		if !isCastKind(a.Kind()) || hasOption(d, a) {
			continue
		}
		if s.offerM&offerTrial != 0 {
			continue // a trial's own menus list nothing that is tried in turn
		}
		if w == nil {
			w = trialStates.Get().(*State)
		}
		if s.finishes(&w, a, p) {
			d.add(a)
		}
	}
	if w != nil {
		trialStates.Put(w)
	}
}
