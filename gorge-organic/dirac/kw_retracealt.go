package dirac

// Retrace beside another cost (CR 702.81a, 118.9d, 601.2b). Retrace's discard is
// an additional cost, so the cast from the graveyard may also be made for one of
// the card's alternative costs or with its optional additional costs. Each such
// way is an offer of its own. Evoke and emerge (kw_altelsewhere.go)
// and bestow (rules/bestow.go bestowRetraceMode) are gorge's offers too. Offspring is
// listed only where bots and people play (Config.OfferAll, Config.PlanFees): gorge
// does not list it.
//
// The action is the hand's one for that way, from the graveyard. The entry keeps
// the way's own mark and is a retrace entry (retraceEntry), so buildCost charges
// the way's mana and buildPickCost asks the discard.

// offerRetraceAlts offers graveyard card o's retrace casts for another cost. The
// caller has checked its timing, its prohibitions and the discard.
//
//go:noinline
func (s *State) offerRetraceAlts(k *prep, d *Decision, p uint8, o Obj, c CardID, av *avail) {
	if k.gen == nil {
		return
	}
	av.delve = 0 // another card's credit
	if k.gen.anyBestow && k.t.Cards[c].HasBestow && !DebugNoBestow {
		s.offerBestowGraveCard(k, d, p, o, c, av, TCode(retraceTgt)) // kw_bestow.go
	}
	if !s.offerAll(p) && !s.planFees() {
		return
	}
	if k.t.Cards[c].Offspring || !kickConflict(&k.t.Cards[c]) {
		s.offerRetraceOffspring(k, d, p, o, c, av)
	}
}

// offerRetraceOffspring offers graveyard card o's retrace cast with its offspring
// cost, printed or granted (Zinnia, Valley's Voice): two additional costs beside
// the mana cost (CR 702.175a, 702.81a). The action is the kicked retrace cast.
func (s *State) offerRetraceOffspring(k *prep, d *Decision, p uint8, o Obj, c CardID, av *avail) {
	oc := k.t.Cards[c].Kicker // a printed offspring's cost (CardDef.Offspring)
	if !k.t.Cards[c].Offspring {
		var ok bool
		if oc, ok = s.kickGrant(k, p, c, o, false); !ok {
			return
		}
	}
	cost := s.adjustCost(k, p, c, o, addCost(k.t.Cards[c].Cost, oc)) // a reduction applies to the total (CR 601.2f)
	if k.t.Cards[c].NoManaCost || !s.castAffordsR(k, p, c, s.restrOriginOfObj(o), &cost, av) ||
		!s.spellTargetsFeasibleFrom(k, c, p, o) || !s.spellCostsFeasible(k, c, p, o) || s.castHeldOut(o) {
		return
	}
	d.add(MakeAction(AkCast, TCode(o), TCode(retraceTgt), 2|1)) // seat-ok: cast-mode bits
}
