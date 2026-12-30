package dirac

// The search that taps for a play only a source like Solar Transformer pays (tapXScript) tries each source's plain ability first, in
// battlefield order, and prices a Phyrexian pip, or a {B} beside K'rrik, Son of Yawgmoth, as nothing: life may pay it. So of two
// Transformers it tapped the first for {C} and the second for Wight of the Reliquary's {G}, and nothing was left to make the {B}: only
// the 2 life remained. How a pip is paid is the player's choice (CR 107.4f, 601.2b).

// DebugPhyPlainTaps leaves those taps in (mutation tests).
var DebugPhyPlainTaps bool

// tapXSparePlain takes the taps for a source's plain mana out of path, the script found for play a, if a is payable without them, and
// returns the path's length: what they make the payment can still make itself.
func (s *State) tapXSparePlain(k *prep, a Action, p uint8, path []tapXStep) int {
	if DebugPhyPlainTaps {
		return len(path)
	}
	if !s.phyPlay(k, a) {
		return len(path)
	}
	var rest [maxTapXPath]tapXStep
	n := 0
	for _, st := range path {
		switch st.kind {
		case tapXPlain:
		case tapXAct:
			rest[n] = st
			n++
		default:
			return len(path) // a trigger's answer belongs to the taps before it
		}
	}
	if n == len(path) || n == 0 {
		return len(path)
	}
	t := s.fork()
	defer s.unfork()
	t.tapXPlay(k, p, rest[:n])
	var d Decision
	if t.g.stalled != s.g.stalled || t.ctl != ctlPriority || t.sp != s.sp || t.npend != s.npend {
		return len(path)
	}
	if t.plainOptions(k, &d, 0); !hasOption(&d, a) || t.planKillsPayer(k, a, p) {
		return len(path)
	}
	return copy(path, rest[:n])
}

// phyPlay reports whether cast or ability a has a Phyrexian pip, printed or written so beside K'rrik (static_paylifeblack.go).
func (s *State) phyPlay(k *prep, a Action) bool {
	if a.Kind() == AkActivate {
		cost, _, ok := s.activationMana(k, Obj(a.Source()), a.Mode())
		return ok && (cost.Phyrexian() || cost.BlackLife())
	}
	c := k.cards[s.castFaceCard(k, a)].cost
	return c.Phyrexian() || c.BlackLife()
}
