// emerge.go implements the Emerge alternative cast (CR 702.119a): "You may
// cast this spell by sacrificing a creature and paying the emerge cost reduced
// by that creature's mana value."
//
// Emerge is a CASTING OPTION, read directly off the K: line exactly like the
// Flash/Flashback/Bestow/Mutate/MayFlashCost family (engine/cards/keywords.go's
// expandKeywords doc names it), so it is registered here in its own file as
// those keywords are. It is NOT a plain alternative-cost substitution: the
// cast must sacrifice a chosen creature AND reduce the emerge cost by that
// creature's mana value, so it cannot ride keywordAltCost's
// "pay the printed parameter in place of the mana cost" path. The pieces:
//
//   - emergeCost resolves the printed K:Emerge parameter to a Cost and the
//     quality of the permanent to sacrifice (`K:Emerge:5 B B:Artifact` is
//     "emerge from artifact", CR 702.119b; no tail is a creature),
//     withholding every cost shape beyond generic and coloured mana.
//   - emergeOfferCost checks the reduced cost for each sacrifice candidate.
//     sacAsk permits only candidates whose own reduced payment is payable,
//     so an offer cannot turn into an unpayable choice.
//   - the offer (engine/rules/legal.go's hand walk) adds the "emerged" cast mode,
//     and beginCast's "emerged" arm charges the emerge cost plus the Sac part.
//   - sacAsk applies the chosen creature's mana value as a reduction exactly
//     once, after every Sac part is settled, before the mana window reads
//     pc.cost.

package rules

import (
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/effects"
	"github.com/adams-shaun/gorge/engine/rules/pay"
	"github.com/adams-shaun/gorge/engine/state"
)

func init() {
	// The coverage census: kw:Emerge is implemented as a casting option read
	// directly off the K: line (see this file's doc), registered here exactly
	// as bestow.go and mayflash.go register theirs.
	effects.RegisterNonAPI("kw:Emerge")
}

// emergeCost resolves the printed K:Emerge parameter to the base emerge cost.
// Forge's parameter may carry a colon-suffixed quality (`K:Emerge:5 B B:Artifact`):
// "Emerge from [quality]" sacrifices a permanent of that quality instead of a
// creature (CR 702.119b), returned as the sacrifice's spec. Only
// space-separated generic and WUBRGC tokens are admitted; every other parsed
// component (including non-mana, hybrid, snow and life) is withheld rather than
// partially priced.
func emergeCost(f *cards.Face) (Cost, string, bool) {
	if f == nil {
		return Cost{}, "", false
	}
	s, ok := f.KeywordParam("Emerge")
	if !ok {
		return Cost{}, "", false
	}
	s, quality, _ := strings.Cut(s, ":")
	if quality = strings.TrimSpace(quality); quality == "" {
		quality = "Creature"
	}
	s = strings.TrimSpace(s)
	if s == "" {
		return Cost{}, "", false
	}
	// Validate the input grammar, not just Unknown: ParseCost understands
	// many real cost parts that Emerge's generic-only reduction does not.
	for token := range strings.FieldsSeq(s) {
		if len(token) == 1 && strings.ContainsAny(token, "WUBRGC") {
			continue
		}
		for _, ch := range token {
			if ch < '0' || ch > '9' {
				return Cost{}, "", false
			}
		}
	}
	c := ParseCost(s)
	if len(c.Unknown) > 0 || c.X > 0 || c.Life != 0 || c.Snow != 0 || c.Tap ||
		len(c.Hybrid) != 0 || len(c.Phyrexian) != 0 || len(c.Twobrid) != 0 || len(c.HybridPhyrexian) != 0 ||
		len(c.Sac) != 0 || len(c.Discard) != 0 || len(c.SubCounter) != 0 || len(c.AddCounter) != 0 ||
		len(c.Exile) != 0 || len(c.Reveal) != 0 || len(c.RevealChosen) != 0 || len(c.Behold) != 0 ||
		len(c.TapPermanent) != 0 || len(c.Blight) != 0 || c.Forage || len(c.Draw) != 0 ||
		len(c.Energy) != 0 || len(c.LifeX) != 0 || c.LifeHalfUp || len(c.DamageYou) != 0 ||
		len(c.GainLife) != 0 ||
		len(c.Return) != 0 || len(c.PutToLib) != 0 || len(c.MoveToGrave) != 0 || len(c.Mill) != 0 ||
		len(c.Evidence) != 0 || len(c.RollDice) != 0 {
		return Cost{}, "", false
	}
	return c, quality, true
}

// emergeGrantMode is the cast mode of a granted emerge beside a printed one, the
// blitzed_grant_N convention: the two are different alternative costs (CR
// 601.2b), so each is its own offer. An emerge the spell has only by grant is
// the plain "emerged".
const emergeGrantMode = "emerged_grant_2"

// emergePrototypeMode names, for the cost only, the granted emerge of a card
// cast prototyped. Prototyping is no alternative cost (CR 718.3), so it goes
// with emerge, and "its mana cost" is then the prototype one (CR 718.3b). The
// option is Mode "prototype" with KickRoute "emerged".
const emergePrototypeMode = "emerged_prototype"

// offerEmergePrototype offers that cast beside the prototyped one, whose timing
// the caller has checked.
func offerEmergePrototype(w *legalWalk, p state.PlayerID, id state.ObjID, f *cards.Face) {
	if !w.e.stackKeywordPossibleH(id, kwhEmerge) {
		return
	}
	base, ok := w.e.emergeBase(id, f, emergePrototypeMode)
	if !ok || w.castRestrictedCostPrototype(p, id, base) || !w.e.castTargetsAvailable(p, id, f.SpellAbility()) {
		return
	}
	if _, ok := w.e.emergeOfferCost(p, id, f, emergePrototypeMode, func(c Cost) bool {
		return w.addCostCastable(p, id, c, kickScope("emerged", "prototype"))
	}); ok {
		w.out = append(w.out, decision.Option{Index: len(w.out), Kind: optCast, Obj: id, Mode: "prototype",
			KickRoute: "emerged", Label: "Cast " + f.Name + " (prototype) (emerged)"})
	}
}

// emergeCostFor is the emerge cost, and the quality to sacrifice, that an
// "emerged" or emergeGrantMode cast of id pays: the printed K:Emerge line's, or
// a layer-6 grant's (Herigast, Erupting Nullkite: "Each creature spell you cast
// has emerge. The emerge cost is equal to its mana cost."), read as the spell
// it will be on the stack. A granted cost is only ever CardManaCost, the
// spell's own mana cost, whose symbols beyond generic the reduction leaves alone
// (CR 702.119a). Withheld: a spell with no mana cost (CR 118.6). An {X} in it is
// generic mana once its value is chosen (CR 107.3a), and the reduction takes
// from it what the printed generic part leaves (reduceGeneric).
func (e *Engine) emergeCostFor(id state.ObjID, f *cards.Face, mode string) (Cost, string, bool) {
	manaCost := f.ManaCost
	if mode == emergePrototypeMode {
		raw, _, _, ok := state.PrototypeParams(f)
		if !ok {
			return Cost{}, "", false
		}
		manaCost = raw // CR 718.3b
	} else if mode != emergeGrantMode {
		if c, quality, ok := emergeCost(f); ok {
			return c, quality, true
		}
	} else if _, _, ok := emergeCost(f); !ok {
		return Cost{}, "", false
	}
	o := e.G.Obj(id)
	if f == nil || o == nil || o.Face() != f || !e.stackKeywordPossibleH(id, kwhEmerge) {
		return Cost{}, "", false
	}
	for _, k := range e.derivedWith(id, state.ZStack).Keywords {
		if k != emergeCardManaCost {
			continue
		}
		c := ParseCost(manaCost)
		if strings.TrimSpace(manaCost) == "" || len(c.Unknown) > 0 || f.CopyNoManaCost() {
			return Cost{}, "", false
		}
		return c, "Creature", true
	}
	return Cost{}, "", false
}

// emergeCardManaCost is the one granted Emerge line: the cost is the spell's
// mana cost.
const emergeCardManaCost = "Emerge:CardManaCost"

// emergeSacrificePart is the mandatory additional cost every emerge cast pays:
// sacrifice one creature, or one permanent of the keyword's quality (CR
// 702.119a-b). It is a CostPart so the ordinary Sac machinery (sacAsk,
// nonManaCastable, sacrificeCostCandidates) enforces it without a parallel
// path.
func emergeSacrificePart(quality string) CostPart {
	return CostPart{N: 1, Spec: quality}
}

// offerEmerge offers the Emerge cast (CR 702.119a): "cast this spell by
// sacrificing a creature and paying the emerge cost reduced by that
// creature's mana value". It is a casting option, but NOT a plain
// substitution -- the cast sacrifices a creature AND the cost is reduced by
// its mana value -- so it does not ride the keyword family of the hand walk.
// emergeOfferCost composes the printed K:Emerge cost with the mandatory
// Sac<1/Creature> part, priced separately for each sacrifice candidate.
// sacAsk permits only candidates whose own reduced cost remains payable.
// Unsupported printed cost shapes are withheld; the plain cast remains
// unaffected.
func offerEmerge(w *legalWalk, p state.PlayerID, id state.ObjID, f *cards.Face, targetsAvailable func() bool) {
	for _, mode := range [...]string{"emerged", emergeGrantMode} {
		offerKickedEmerge(w, f, decision.Option{Obj: id, Mode: mode}, Cost{}, false)
		if _, ok := kickedEmergeCost(w.e, p, id, f, mode, Cost{}, func(c Cost) bool {
			return w.addCostCastable(p, id, c, spellScope("emerged"))
		}, w.emergeFreed(id)...); ok && targetsAvailable() {
			label := "emerged"
			if mode == emergeGrantMode {
				label += ", granted"
			}
			w.out = append(w.out, decision.Option{Index: len(w.out), Kind: "cast",
				Label: "Cast " + f.Name + " (" + label + ")", Obj: id, Mode: mode})
		}
	}
}

// emergeBase is shared by offer and payment. The additional creature is the
// FIRST Sac part, even when the spell's own SpellAbility prints another cost.
func (e *Engine) emergeBase(id state.ObjID, f *cards.Face, mode string) (Cost, bool) {
	base, quality, ok := e.emergeCostFor(id, f, mode)
	if !ok {
		return Cost{}, false
	}
	base.Sac = append(base.Sac, emergeSacrificePart(quality))
	return pay.WithSpellAbilityExtras(f, base), true
}

// emergeCandidateCost applies ONLY the mandatory Emerge creature's mana value:
// the permanent's own (state.ManaValue), so a prototyped creature reduces by
// its prototype cost's mana value (CR 718.3b), not the printed face's
// (Frogmyr Enforcer prototyped is 4, not 7; exp 281).
func (e *Engine) emergeCandidateCost(base Cost, oid state.ObjID) Cost {
	o := e.G.Obj(oid)
	if o == nil || o.Face() == nil {
		return base
	}
	return reduceGeneric(base, state.ManaValue(e.G, o))
}

// emergeOfferCost checks each candidate against the caller's actual (or
// hypothetical) pool. A best-case price alone must not authorize a smaller
// creature whose own payment is unaffordable. The payment ask repeats this
// candidate-specific constraint against the live pool.
func (e *Engine) emergeOfferCost(p state.PlayerID, id state.ObjID, f *cards.Face, mode string, payable func(Cost) bool) (Cost, bool) {
	return kickedEmergeCost(e, p, id, f, mode, Cost{}, payable)
}

// kickedEmergeCost is emergeOfferCost with kick, a kicker paid on top. The
// reduction reaches it too: it comes off the total cost (CR 601.2f, 702.119a).
// freed is priced beside the creatures p could sacrifice now (emergeFreed).
func kickedEmergeCost(e *Engine, p state.PlayerID, id state.ObjID, f *cards.Face, mode string, kick Cost, payable func(Cost) bool, freed ...state.ObjID) (Cost, bool) {
	base, ok := e.emergeBase(id, f, mode)
	if !ok {
		return Cost{}, false
	}
	base = base.Plus(kick)
	best := int32(-1)
	var priced Cost
	for _, oid := range append(pay.SacrificeCostCandidates(asPayer(e), p, id, base.Sac[0], false), freed...) {
		o := e.G.Obj(oid)
		if o == nil || o.Face() == nil {
			continue
		}
		candidate := e.emergeCandidateCost(base, oid)
		if mv := state.ManaValue(e.G, o); payable(candidate) && mv > best {
			best, priced = mv, candidate
		}
	}
	return priced, best >= 0
}

// emergeFreed is the permanents a mana ability used before the emerge cast of
// hand card id would leave as creatures to sacrifice (attachedCreatures). Only a
// potential walk counts them: the cast itself needs the creature there when it is
// announced (CR 601.2b), and the planner then looks for the way (potentialPlans).
func (w *legalWalk) emergeFreed(id state.ObjID) []state.ObjID {
	if o := w.e.G.Obj(id); w.hyp == nil || o == nil || o.Zone != state.ZHand {
		return nil
	}
	freed, hosts := attachedCreatures(w.e, w.p)
	if len(hosts) == 0 {
		return nil
	}
	return freed
}

// At the sacrifice ask use the same modifier and pool feasibility as the
// offer, but the pending cast's captured modifiers (the card is on the stack
// now). Only mana varies by candidate; the common non-mana parts were checked
// at the offer and are settled independently by sacAsk. The cards exiled for
// delve are already announced here; the rules choose the sacrifice first (CR
// 702.119c, 702.66b), so a player may exile more than the cost still needs.
func (e *Engine) emergeSacPayable(pc *pendingCast, oid state.ObjID) bool {
	return e.emergeSacPayableX(pc, oid, pc.x)
}

// emergeSacPayableX is emergeSacPayable at the value x of an {X} in the cost.
func (e *Engine) emergeSacPayableX(pc *pendingCast, oid state.ObjID, x int32) bool {
	desc := paymentFor(pc.card, false, Cost{})
	desc.XAnnounced = pc.cost.X > 0
	candidate := e.reducingSacCost(pc, oid, x)
	delve := int32(0)
	if e.hasCastDelve(pc.card, pc.isAbility()) {
		// Once the delve exiles are announced they are all the delve this cast
		// gets (CR 601.2f, 702.66a); before that the whole graveyard may help.
		delve = int32(len(pc.delve))
		if !pc.delveDone {
			delve = int32(len(e.G.Zone(state.ZGraveyard, pc.player)))
		}
	}
	if e.unpaidProposal {
		return true // the payment window's sources pay (unpaid_offer_probe.go)
	}
	mods, tax := pc.mods, pc.taxGeneric
	if len(pc.Convoke) > 0 {
		// the taps announced for convoke or improvise pay their part (CR 702.51a, 702.126a)
		candidate, mods, tax = e.applyConvoke(pc, mods.ApplyTaxed(candidate, tax)), costMods{}, 0
	}
	// the rider of the permission it is cast through: mana of any type pays an emerge cost too (CR 609.4b)
	rider := pipRider{AnyColor: pc.mayPlayIgnore, AnyType: pc.mayPlayIgnoreType}
	return e.manaFeasibleDescriptor(pc.player, desc, candidate, mods, tax, delve, rider)
}

// reducingSacCost is the cost of pc at the value x of an {X} in it once oid is its
// emerge sacrifice. An Offering cast prices the candidate symbol by symbol instead.
func (e *Engine) reducingSacCost(pc *pendingCast, oid state.ObjID, x int32) Cost {
	if offeringCast(pc) {
		return offeringCandidateCost(e.G, pc.cost, oid)
	}
	return e.emergeCandidateCost(pc.cost.WithX(x), oid)
}

// emergeSacAbsorbs reports whether, with oid as the emerge sacrifice, the cost
// still has something for each permanent announced for convoke or improvise to
// pay. The reduction is part of the total cost (CR 601.2f, 702.119a) and the
// taps pay that cost (CR 702.51a, 702.126a): beside a creature that leaves no
// generic mana, no artifact can be tapped for it.
func (e *Engine) emergeSacAbsorbs(pc *pendingCast, oid state.ObjID, x int32) bool {
	return len(pc.Convoke) == 0 ||
		e.convokeAbsorbs(pc, pc.mods.ApplyTaxed(e.reducingSacCost(pc, oid, x), pc.taxGeneric), pc.Convoke, false)
}

// emergeSacsAbsorbing is the candidates that leave every announced tap something
// to pay, or all of them when none does.
func (e *Engine) emergeSacsAbsorbing(pc *pendingCast, candidates []state.ObjID) []state.ObjID {
	var out []state.ObjID
	for _, oid := range candidates {
		if e.emergeSacAbsorbs(pc, oid, pc.x) {
			out = append(out, oid)
		}
	}
	if len(out) == 0 {
		return candidates
	}
	return out
}

// applyEmergeReduction folds the actual chosen sacrifice's mana value into the
// emerge cast's cost exactly once. Called from sacAsk after every Sac part has
// been settled and before the mana window reads pc.cost, so the reduction is
// part of the cost the payment charges while still composing under the CR
// 601.2f modifiers manaToPay applies afterwards. Idempotent through emergeDone
// so the continueCast re-entries a suspended mana window makes cannot subtract
// twice.
func (e *Engine) applyEmergeReduction(pc *pendingCast) {
	if !pc.emerge || pc.emergeDone {
		return
	}
	pc.cost = e.emergeCandidateCost(pc.cost, pc.emergeSac)
	pc.emergeDone = true
}

// emergeXPending reports an emerge cast with an {X} whose creature is not chosen
// yet: X is announced first (CR 601.2b), and a value is legal while some
// creature's mana value leaves it payable.
func emergeXPending(pc *pendingCast) bool {
	return !pc.isAbility() && pc.emerge && !pc.emergeDone && pc.cost.X > 0
}

// emergeXBound is how much of an announced {X} the emerge reduction can pay, at
// most: the largest mana value among the creatures the player may sacrifice.
func (e *Engine) emergeXBound(pc *pendingCast) (n int32) {
	for _, oid := range pay.SacrificeCostCandidates(asPayer(e), pc.player, pc.card, pc.cost.Sac[0], false) {
		if o := e.G.Obj(oid); o != nil && o.Face() != nil {
			n = max(n, state.ManaValue(e.G, o))
		}
	}
	return n
}

// emergeXPayable reports whether some creature leaves the cast payable at x.
func (e *Engine) emergeXPayable(pc *pendingCast, x int32) bool {
	return slices.ContainsFunc(pay.SacrificeCostCandidates(asPayer(e), pc.player, pc.card, pc.cost.Sac[0], false), func(oid state.ObjID) bool {
		return e.emergeSacPayableX(pc, oid, x)
	})
}

// emergeXAbsorbs reports whether some creature leaves the cast payable at x and
// every announced tap something to pay (emergeSacAbsorbs).
func (e *Engine) emergeXAbsorbs(pc *pendingCast, x int32) bool {
	return len(pc.Convoke) == 0 || slices.ContainsFunc(pay.SacrificeCostCandidates(asPayer(e), pc.player, pc.card, pc.cost.Sac[0], false), func(oid state.ObjID) bool {
		return e.emergeSacPayableX(pc, oid, x) && e.emergeSacAbsorbs(pc, oid, x)
	})
}

// reduceGeneric subtracts n mana from c's GENERIC component only: the coloured
// pips are requirements the spell still carries, so {5}{U}{U} reduced by mana
// value 10 is {U}{U}, never zero. The reduction is one of the total cost (CR
// 601.2f, 702.119a), so what the generic part leaves of n is kept as a negative
// amount: a tax and an announced {X} join it before the composition floors it at
// zero (pay.CostMods.ApplyTaxedTo). Unsupported printed Emerge cost shapes are
// withheld by emergeCost before this reducer can be reached.
func reduceGeneric(c Cost, n int32) Cost {
	if n > 0 {
		c.Generic -= n
	}
	return c
}

// flooredGeneric is c with n less generic mana, never below zero.
func flooredGeneric(c Cost, n int32) Cost {
	c.Generic = max(0, reduceGeneric(c, n).Generic)
	return c
}

// emergeSacManaKept drops from out[base:] the mana abilities of id, the elected
// sacrifice of the emerge cast in progress, whose own cost sacrifices it: one
// Treasure is mana or the emerge sacrifice, never both (CR 601.2h, 702.119c). A
// {T} ability stays: the permanent is still there while mana abilities are
// activated (CR 601.2g).
func (e *Engine) emergeSacManaKept(out []*cards.SA, base int, p state.PlayerID, id state.ObjID) []*cards.SA {
	n := base
	for _, ma := range out[base:] {
		selfSac := false
		for _, part := range e.manaAbilityCC(p, id, ma).Cost.Sac {
			selfSac = selfSac || pay.IsSelfDiscardSpec(pay.SacrificeMatchSpec(part.Spec))
		}
		if !selfSac {
			out[n] = ma
			n++
		}
	}
	return out[:n]
}
