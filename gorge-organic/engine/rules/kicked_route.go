package rules

import (
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/rules/pay"
	"github.com/adams-shaun/gorge/engine/state"
)

// Kicker on a cast that is not the ordinary one from hand.
//
// Kicker is an optional additional cost (CR 702.33a), so it may be paid
// whatever the spell's base cost is and wherever it is cast from: through a
// may-play permission, for its flashback cost, with retrace, for an alternative
// cost, or without paying its mana cost at all (CR 118.8, 118.9d).
//
// Entwine (CR 702.42a) and replicate (CR 702.56a) are optional additional costs as
// well, and go the same way: "kicked" below covers them, except where a rule asks
// whether the spell was kicked.
//
// Such an offer is the BASE cast with kicker on top. Its Mode is a kicked one,
// so a seat reads it like the kicked cast from hand, and its KickRoute names
// the base cast. decision.KickBase turns the option back into the base cast's option;
// beginCast and the potential planner start from that, so the permission's
// cost, riders, use limit and the card's later destination are the base cast's
// own, and the kicker cost is added to whatever that cast charges.

// kickScope is the cost scope of a cast in mode with kick paid on top of it.
func kickScope(mode, kick string) costScope {
	s := spellScope(mode)
	s.Prototype = kick == "prototype"
	s.Kicked = modeIsKicked(kick)
	return s
}

// optionScope is the cost scope of the cast o describes.
func optionScope(o decision.Option) costScope {
	base, kick := decision.KickBase(o)
	if base.Mode == bestowRetraceMode {
		base.Mode = altMode(altBestow)
	}
	return kickScope(base.Mode, kick)
}

// castScope is the cost scope of the pending spell cast.
func (pc *pendingCast) castScope() costScope {
	s := kickScope(pc.mode, pc.kick)
	s.MayPlay = pc.viaMayPlay
	return s
}

// kicked reports whether the pending cast pays a kicker: as its cast mode, or
// on top of another way of casting.
func (pc *pendingCast) kicked() bool {
	return modeIsKicked(pc.kick) || modeIsKicked(pc.mode)
}

// prototyped reports whether the pending cast is a prototyped one (CR 718.3).
func (pc *pendingCast) prototyped() bool { return pc.kick == "prototype" || pc.mode == "prototype" }

// kickedMode is the kicked mode of the pending cast, or its cast mode.
func (pc *pendingCast) kickedMode() string {
	if pc.kick != "" {
		return pc.kick
	}
	return pc.mode
}

// kickerPart is one kicked version of a cast: the option's mode, its label
// and the additional cost.
type kickerPart struct {
	mode, label string
	cost        Cost
}

// kickHeads are the keywords kickerParts reads.
const kickHeads = phKicker | phEntwine | phReplicate

// kickerParts are f's kicked versions: one for a single Kicker, and part 1,
// part 2 and both for the and/or Kicker (CR 601.2b); or its entwined one, or
// its replicated one at one payment (replicateAsk settles how many).
func kickerParts(f *cards.Face) []kickerPart {
	if c1, c2, ok := twoPartKickerCosts(f); ok {
		return []kickerPart{{"kicked1", "kicked 1", c1}, {"kicked2", "kicked 2", c2}, {"kickedboth", "kicked both", c1.Plus(c2)}}
	}
	if kc, ok := kickerCost(f); ok {
		return []kickerPart{{"kicked", "kicked", kc}}
	}
	if ec, ok := entwineCost(f); ok && isCharmSpell(f) {
		return []kickerPart{{"entwined", "entwined", ec}}
	}
	if rc, ok := replicateCost(f); ok {
		return []kickerPart{{"replicated", "replicated", rc}}
	}
	return nil
}

// kickerCostOf is the additional cost of f's kicked mode.
func kickerCostOf(f *cards.Face, mode string) (Cost, bool) {
	for _, k := range kickerParts(f) {
		if k.mode == mode {
			return k.cost, true
		}
	}
	return Cost{}, false
}

// kickedTargetsAvailable is the target census of a kicked cast (CR 601.2c). The
// plain cast's targets suffice, or the kicked cast has targets of its own; an
// entwined one needs every mode's.
func kickedTargetsAvailable(e *Engine, p state.PlayerID, id state.ObjID, f *cards.Face, mode string) bool {
	return kickedTargetsAvailableOver(e, p, id, f, mode, func() bool { return e.castTargetsAvailable(p, id, f.SpellAbility()) })
}

// kickedTargetsAvailableOver is kickedTargetsAvailable over the caller's own
// plain census. The kicked cast's own links are judged as the spell's.
func kickedTargetsAvailableOver(e *Engine, p state.PlayerID, id state.ObjID, f *cards.Face, mode string, plain func() bool) bool {
	sa := f.SpellAbility()
	switch mode {
	case "entwined":
		return plain() && entwinedTargetsAvailable(e, p, id, f)
	case "replicated":
		return plain()
	}
	return (plain() || asOfferedSpell(e, id, func() bool { return kickedWaivedRootTargetsAvailable(e, p, id, sa) })) &&
		asOfferedSpell(e, id, func() bool { return e.kickedChainTargetsAvailable(p, id, sa) })
}

// offerKickedRoute offers the kicked versions of the cast base describes. cost
// is what that cast charges before the spell ability's own additional costs and
// without a convoke credit: creatures may pay for the kicker too (CR 702.51a).
func offerKickedRoute(w *legalWalk, f *cards.Face, base decision.Option, cost Cost, scope costScope) {
	if w.printedHeads(f)&kickHeads == 0 {
		return
	}
	e, p, id := w.e, w.p, base.Obj
	suffix := ""
	switch base.Mode {
	case "mayplay":
	case "":
		suffix = " (alternative cost)"
	default:
		suffix = " (" + base.Mode + ")"
	}
	for _, k := range kickerParts(f) {
		scope.Kicked = modeIsKicked(k.mode)
		total := cost.Plus(k.cost)
		uncredited := total
		taps := e.hasCastConvoke(id) || e.hasCastImprovise(id)
		if taps {
			credited, used := e.convokeCost(p, id, pay.PayerCost(asPayer(e), p, total))
			total, _ = e.improviseCost(p, id, credited, used)
		}
		total = pay.WithSpellAbilityExtras(f, total)
		// the taps pay a cost increase as well (CR 601.2f)
		if w.castRestrictedCost(p, id, total) || !w.altAddOfferCastable(p, id, f, total, scope) &&
			!(taps && len(altAddCostParts(f)) == 0 && w.offerCastableTapped(p, id, pay.WithSpellAbilityExtras(f, uncredited), scope)) ||
			!kickedTargetsAvailable(e, p, id, f, k.mode) {
			continue
		}
		w.out = append(w.out, kickedOption(len(w.out), f, base, k, suffix))
	}
}

// tapCredited is cost less what p's creatures and artifacts can pay of it for
// the spell id (CR 702.51a, 702.126a).
func tapCredited(e *Engine, p state.PlayerID, id state.ObjID, cost Cost) Cost {
	if e.hasCastConvoke(id) || e.hasCastImprovise(id) {
		credited, taps := e.convokeCost(p, id, pay.PayerCost(asPayer(e), p, cost))
		cost, _ = e.improviseCost(p, id, credited, taps)
	}
	return cost
}

// offerKickedAlts offers the kicked versions of a hand cast's alternative costs
// (alternativeCosts: Omniscience, Primal Prayers). off sorcery timing only an
// alternative that may be cast as though it had flash is one (flashOnly).
func offerKickedAlts(w *legalWalk, id state.ObjID, f *cards.Face, flashOnly bool) {
	if w.printedHeads(f)&kickHeads == 0 {
		return
	}
	for i, alt := range w.e.alternativeCosts(w.p, id) {
		// An announced X (the Shoal cycle) binds the alternative's own exile
		// part and no kicker card carries it.
		if flashOnly && !alt.flash || alt.announce != "" || alt.manaRestriction != "" && !pay.OnlyTagKnown(alt.manaRestriction) {
			continue
		}
		scope := spellScope("")
		scope.OnlyTag = alt.manaRestriction
		offerKickedRoute(w, f, decision.Option{Obj: id, AltCostIndex: i + 1}, alt.cost, scope)
	}
}

// offerKickedEmerge offers the kicked versions of the emerge cast base describes
// (Herigast, Erupting Nullkite's grant over a kicker creature), each while some
// creature to sacrifice leaves its total payable. add is what casting the card
// from where it lies costs beside that (elsewhereAlt), mayPlay whether a may-play
// permission allows it.
func offerKickedEmerge(w *legalWalk, f *cards.Face, base decision.Option, add Cost, mayPlay bool) {
	if !w.printedHeads(f).has(phKicker) {
		return
	}
	p, id := w.p, base.Obj
	base.Kind = optCast
	for _, k := range kickerParts(f) {
		scope := kickScope("emerged", k.mode)
		scope.MayPlay = mayPlay
		if _, ok := kickedEmergeCost(w.e, p, id, f, base.Mode, k.cost, func(c Cost) bool {
			return w.addCostCastable(p, id, c.Plus(add), scope)
		}, w.emergeFreed(id)...); ok && kickedTargetsAvailable(w.e, p, id, f, k.mode) {
			w.out = append(w.out, kickedOption(len(w.out), f, base, k, " ("+base.Mode+")"))
		}
	}
}

// kickedOption is the option of the cast base with k paid on top.
func kickedOption(index int, f *cards.Face, base decision.Option, k kickerPart, suffix string) decision.Option {
	o := base
	o.Index, o.Kind, o.Mode, o.AltCostIndex, o.KickRoute = index, optCast, k.mode, 0, decision.KickRouteOf(&base)
	o.Label = "Cast " + f.Name + " (" + k.label + ")" + suffix
	return o
}

// potentialKickedRouteCost is the raw cost of the cast base with kick on top,
// as beginCast charges it, for the potential planner.
func (e *Engine) potentialKickedRouteCost(p state.PlayerID, id state.ObjID, f *cards.Face, base decision.Option, kick string) (Cost, bool) {
	if decision.FaceMode(kick) {
		return faceRouteCost(e, p, id, base, kick)
	}
	kc, ok := kickerCostOf(f, kick)
	if !ok {
		return Cost{}, false
	}
	if base.Mode == "" {
		alts := e.alternativeCosts(p, id)
		if base.AltCostIndex > len(alts) || alts[base.AltCostIndex-1].manaRestriction != "" {
			return Cost{}, false
		}
		return pay.WithSpellAbilityExtras(f, alts[base.AltCostIndex-1].cost).Plus(kc), true
	}
	if potentialModeBaseCostCodes.Code(base.Mode) == potentialModeBaseCostEmerged {
		cost, ok := kickedEmergeCost(e, p, id, f, base.Mode, kc, func(Cost) bool { return true })
		add, _, lets := e.elsewhereAlt(p, id, base.MayPlayPerm, base.Mode)
		return cost.Plus(add), ok && lets
	}
	cost, ok := e.potentialModeBaseCost(p, id, f, base)
	return cost.Plus(kc), ok
}

// optKicker is the Option.Kind of playKickAsk's answers.
const optKicker = "kicker"

// playKickAsk asks for the kicker of a spell an effect has a player cast as it
// resolves (cascade, discover, Etali, Amped Raptor): beginPlay's cast comes from
// no menu, and the kicker is an additional cost whatever the cast charges (CR
// 118.9d, 601.2b, 702.33a). The first option declines, unless only a kicked spell
// has a target (CR 601.2c); the others are the kicked versions that can be paid
// and that have a target, with Amount their place in kickerParts plus one. With
// no such version, or no other way to cast it, there is nothing to ask. Entwine is
// asked for the same way, and replicate by its own count question.
func playKickAsk(e *Engine) bool {
	pc := e.cast
	if pc == nil || !pc.kickAsk {
		return false
	}
	pc.kickAsk = false
	o := e.G.Obj(pc.card)
	if o == nil || o.Face() == nil || printedHeadsOf(o.Face())&kickHeads == 0 {
		return false
	}
	f := o.Face()
	word, parts := "kicker", kickerParts(f)
	if len(parts) == 1 && parts[0].mode == "replicated" {
		// The count is replicateAsk's question, which declines at none.
		if e.countCandPayable(pc, pc.cost.Plus(parts[0].cost)) {
			pc.kick = "replicated"
			pc.replicateParam, pc.replicateSet = f.KeywordCostParam("Replicate")
		}
		return false
	}
	if len(parts) == 1 && parts[0].mode == "entwined" {
		word = "entwine"
	}
	kicked := playKickVersions(e, pc, f)
	if len(kicked) == 0 {
		return false
	}
	d := &decision.Decision{Player: pc.player, Kind: decision.KChoose, Min: 1, Max: 1,
		Prompt: "Pay the " + word + " cost of " + e.targetName(pc.card) + "?", Source: pc.card}
	if e.castTargetsAvailable(pc.player, pc.card, f.SpellAbility()) {
		d.Options = append(d.Options, decision.Option{Kind: optKicker, Label: "No " + word})
	} else if len(kicked) == 1 {
		answerPlayKick(e, pc, kicked[0].Amount) // the one legal way to cast it
		return false
	}
	for _, o := range kicked {
		o.Index = len(d.Options)
		d.Options = append(d.Options, o)
	}
	e.choosing = chooseCast
	e.ask(d)
	return true
}

// playKickPayable reports whether the caster can pay k on top of the pending
// cast (playKickPays).
func playKickPayable(e *Engine, pc *pendingCast, k kickerPart) bool {
	saved := *pc
	defer func() { *pc = saved }()
	payPlayKick(e, pc, k)
	return pay.NonManaCastable(asPayer(e), pc.player, pc.card, pc.cost, false, "") && playKickPays(e, pc)
}

// payPlayKick makes the pending cast the kicked one: the kicker joins its cost,
// and the cost modifiers are the kicked spell's.
func payPlayKick(e *Engine, pc *pendingCast, k kickerPart) {
	pc.kick, pc.cost = k.mode, pc.cost.Plus(k.cost)
	extra := pc.mods.Extra // already folded into the cost (foldRaiseExtra)
	pc.mods = e.costModifiersForTargets(pc.player, pc.card, pc.castScope(), nil)
	pc.mods.Extra = extra
}

// answerPlayKick settles playKickAsk: n is the chosen version's Amount.
func answerPlayKick(e *Engine, pc *pendingCast, n int) {
	if o := e.G.Obj(pc.card); n > 0 && o != nil && o.Face() != nil {
		if ks := kickerParts(o.Face()); n <= len(ks) {
			payPlayKick(e, pc, ks[n-1])
		}
	}
}

// PlayKickerAsk reports whether the pending decision is playKickAsk's, or the
// replicate count of such a cast. A replay of a recording made before the engine asked declines it there
// (dirac/oracle ScriptPolicy).
func (e *Engine) PlayKickerAsk() bool {
	d := e.Pending()
	if d == nil || d.Kind != decision.KChoose || len(d.Options) == 0 {
		return false
	}
	return d.Options[0].Kind == optKicker ||
		castAnswerCodes.Code(d.Options[0].Kind) == castAnswerReplicate && e.cast != nil && e.cast.mode == "play"
}
