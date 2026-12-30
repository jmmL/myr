package rules

import (
	"slices"
	"strconv"
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/effects"
	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// entryCloneBody reports whether m is the "you may have this enter as a copy"
// keyword replacement (K:ETBReplacement:Copy:...:  Clone, Spark Double).
// Those bodies run AFTER the move, so the pre-move match collection saw only
// the entering card's own printed face.
func entryCloneBody(m replMatch) bool {
	return m.repl != nil && m.repl.With != nil &&
		m.repl.IsETBReplacementKeyword() && effects.IsCloneAPI(m.repl.With)
}

// applyInheritedEntryReplacements runs the as-enters replacements that the
// permanent's COPIABLE face gained from the entry copy just applied. CR
// 707.5/707.6: when a permanent enters as a copy of a permanent whose copiable
// values include an "as this enters" replacement (Primal Clay's Layer$ Copy
// choice), that replacement applies to the entering copy and its controller
// makes a fresh choice. The new choice is a second copy effect over the values
// the template's own choice gave it, so the permanent has the abilities of both
// and the power and toughness of the later one (CR 707.2, 707.9b; the rulings on
// Corrupted Shapeshifter and Primal Plasma). The move itself already happened
// (ReplacementResult$ Updated), so only the copied line's body runs -- never the
// fold.
func applyInheritedEntryReplacements(e inheritedEntryEngine, g *state.Game, ev events.Event) {
	if ev.Kind != events.MoveZone || ev.To != state.ZBattlefield {
		return
	}
	o := g.Obj(ev.Obj)
	if o == nil || o.Zone != state.ZBattlefield || o.CopyFace == nil {
		return
	}
	f := e.replacementFace(ev.Obj, ev)
	if f == nil {
		return
	}
	for i := range f.Repls {
		r := &f.Repls[i]
		if !replacementEventNameMatches(r.Event, "Moved") || r.With == nil ||
			!(r.IsCopyLayer() || inheritedEntryModeChoice(r) || inheritedEntryCounterBody(r) || effects.IsEntryTap(r.With)) {
			continue
		}
		m := replMatch{id: ev.Obj, face: f, repl: r}
		if !e.replacementMatches(*r, ev.Obj, ev) {
			continue
		}
		e.runReplaceWith(e.replCtx(m, ev), ev.Obj, r.With, nil)
	}
}

// inheritedEntryModeChoice reports whether r is a printed "As this enters,
// choose <mode>" keyword replacement (K:ETBReplacement:Other: a GenericChoice
// with SetChosenMode, Phenomenon Investigators). It is part of the copiable
// values a copy enters with (CR 707.2, 614.12), so the copy makes the choice
// as it enters; it has no earlier application on the copy basis to re-base.
func inheritedEntryModeChoice(r *cards.Repl) bool {
	return r.IsETBReplacementKeyword() && effects.IsGenericChoiceAPI(r.With)
}

// inheritedEntryCounterBody reports whether r is a printed "enters with
// counters" line the entry fold leaves on the ordinary body path
// (entryBodyAbsorbableMatch): a choice of counter kinds (Flycatcher Giraffid),
// a conditional line, or one whose body goes on to place a second kind (Dust
// Animus: "If you control five or more untapped lands, enters with two +1/+1
// counters and a lifelink counter"). The fold never saw it on a copy's behalf,
// so the copy meets it here, after the copy applies (CR 614.12, 707.5), where
// the body reads its own condition. Only a line about the permanent itself: one
// about a group it belongs to (Gorma, the Gullet's "Nontoken creatures you
// control enter with ...") does not apply to its own entry (CR 614.12).
func inheritedEntryCounterBody(r *cards.Repl) bool {
	return entryCounterBody(r) && r.ParamStr(cards.PKReplacementResult) == "Updated" &&
		selfScopedSpec(r.ParamStr(cards.PKValidCard)) &&
		!entryBodyAbsorbableMatch(*r, false)
}

// A copied self "enters tapped" line (Goldmire Bridge's Moved ... ReplaceWith$
// ETBTapped, a bare Tap|ETB$ True body) is inherited the same way: a clone
// that elects it enters tapped (CR 614.12, 707.5).

// inheritedEntryEngine is the narrow set of engine operations the inherited
// as-enters replacement walk needs. A free function taking *Engine would be
// an Engine method to codeshape's surface ratchet.
type inheritedEntryEngine interface {
	replacementFace(state.ObjID, events.Event) *cards.Face
	replacementMatches(cards.Repl, state.ObjID, events.Event) bool
	replCtx(replMatch, events.Event) *effects.Ctx
	runReplaceWith(*effects.Ctx, state.ObjID, *cards.SA, *events.Event)
}

// entryCopyUnit is the newest live effect that made id a copy of another
// object, nil when there is none.
func entryCopyUnit(copies []ContinuousEffect, id state.ObjID) (unit *ContinuousEffect) {
	for i := range copies {
		ce := &copies[i]
		if ce.Layer == LCopy && ce.CloneTarget == id && ce.CloneSource != id && (unit == nil || ce.Timestamp > unit.Timestamp) {
			unit = ce
		}
	}
	return unit
}

// replRedirect records one destination-changing move replacement in flight:
// the move it replaced and the identities (replIdentity) of every
// replacement already applied to that event.
type replRedirect struct {
	orig    events.Event
	applied []string
}

// replIdentity names one replacement match stably across re-collection: an
// Effect-created one by its registration key, a printed one by its source
// object and line.
func replIdentity(m replMatch) string {
	if m.key != "" {
		return m.key
	}
	return strconv.Itoa(int(m.id)) + "|" + m.repl.Event + "|" + m.repl.ParamStr(cards.PKReplaceWith) +
		"|" + m.repl.ParamStr(cards.PKDescription)
}

// redirectRecheck reports whether a move emitted inside a replacement body
// needs its own replacement pass: the MODIFIED event of the in-flight
// destination-changing replacement (the replaced object going to a zone other
// than the one it originally would have; CR 616.1f, Magus of the Will
// exiling the Mox Diamond its own replacement puts into the graveyard), or
// any other move a replacement body makes (a fresh zone-change event that
// CR 614.5 does not exempt: The Mindskinner's damage body mills cards and
// each must still meet Leyline of the Void's "exile instead", CR 614.6,
// 701.17). The replacingEvent/redirect guard keeps the other
// applyingReplacement users (fixture placement, entry counter staging, a
// declined optional move's re-emit) on their direct path.
func (e *Engine) redirectRecheck(ev events.Event) bool {
	if ev.Kind != events.MoveZone {
		return false
	}
	r := e.replRedirect
	if r != nil && r.orig.Kind == events.MoveZone && ev.Obj == r.orig.Obj && ev.To != r.orig.To {
		return true
	}
	return e.replacingEvent != nil || r != nil
}

// applyRedirectReplacements is the replacement pass over a body's move,
// skipping every replacement already applied to the in-flight event (CR
// 614.5) when ev is that event: its modified destination, or the same
// obj/from/to re-emitted. A different object is a fresh event with no
// applied set, so any outer exclusion is cleared (a second card for Rest in
// Peace). The redirect lineage is cleared for the pass and restored after.
func (e *Engine) applyRedirectReplacements(ev events.Event) (events.Event, bool) {
	savedExclude, savedRedirect := e.replExclude, e.replRedirect
	r := e.replRedirect
	e.replExclude = nil
	if r != nil && r.orig.Kind == events.MoveZone && ev.Obj == r.orig.Obj &&
		(ev.To != r.orig.To || ev.From == r.orig.From) {
		e.replExclude = r.applied
	}
	e.replRedirect = nil
	replaced, handled := e.applyReplacements(ev)
	e.replExclude, e.replRedirect = savedExclude, savedRedirect
	return replaced, handled
}

// dropAppliedReplacements removes the matches a CR 616.1f recheck excludes.
func (e *Engine) dropAppliedReplacements(matches []replMatch) []replMatch {
	if len(e.replExclude) == 0 {
		return matches
	}
	out := matches[:0:0]
	for _, m := range matches {
		skip := false
		id := replIdentity(m)
		for _, x := range e.replExclude {
			if x == id {
				skip = true
				break
			}
		}
		if !skip {
			out = append(out, m)
		}
	}
	return out
}

// composeUpdatedReplacements applies every applicable "Updated" replacement
// to one MoveZone event: the original event is emitted and triggers fire
// once, then each With is resolved in the deterministic scan order (CR
// 616.1f, each applicable replacement gets one opportunity). This is the
// composition a competing set of entry replacements needs -- a permanent that
// both "enters tapped" (Blind Obedience) and "enters with three +1/+1
// counters" (Triskelion) finishes BOTH attrs set, not whichever the scan
// reached first.
func (e *Engine) composeUpdatedReplacements(ev events.Event, matches []replMatch) (events.Event, bool) {
	// CR 616.1's order choice for the one Updated shape where the order can
	// change the result: a tap and an untap competing over the same tapped
	// bit (the last body applied wins), or any body the commute
	// classification cannot name. The pure-augment competitions (taps with
	// PutCounter riders) land the same result in every order, so no decision
	// nobody answers differently is posed. The pose is a queue append: a
	// competition that arrived while another decision was outstanding parks
	// behind it and is asked when the queue drains (Submit's tail), and a
	// competition whose affected controller has left the game makes no
	// choices (CR 800.4a) and falls through to the deterministic scan-order
	// composition below.
	var cands []replMatch
	for _, m := range matches {
		if m.repl.With != nil {
			cands = append(cands, m)
		}
	}
	// CR 616.1c: an effect that has the object enter as a copy is applied
	// before any other, so it is never offered in an order choice. The rest
	// is judged after it (CR 616.1f).
	if i := soleEntryCopy(cands); i >= 0 {
		return e.resumeUpdatedComposition(replChoice{kind: replChoiceUpdated,
			ev: ev, cands: cands, before: e.retainTriggerBefore(),
			damaging: e.damaging, combatDamaging: e.combatDamaging, dmgSrcOverride: e.dmgSrcOverride,
			inResolution: e.resolvingObj != 0 || e.answerInResolution}, i), true
	} else if p, ok := e.moveAffectedPlayer(ev); ok && len(cands) > 1 && !updatedReplacementsCommute(cands) {
		e.replChoices = append(e.replChoices, replChoice{kind: replChoiceUpdated,
			ev: ev, cands: cands, before: e.retainTriggerBefore(),
			damaging: e.damaging, combatDamaging: e.combatDamaging, dmgSrcOverride: e.dmgSrcOverride,
			inResolution: e.resolvingObj != 0 || e.answerInResolution})
		if e.pending == nil {
			e.askReplacementChoice(p)
		}
		return events.Event{Kind: events.Note, Obj: ev.Obj, Player: ev.Player,
			Text: "entry awaiting replacement-order choice"}, true
	}
	departing, link, controller := e.captureSourceLifelinkLKI(ev)
	stored := ev
	absorbed := e.foldEntryMove(&stored, false)
	e.loop.observeFrom(&stored, e.damaging, len(e.G.Objs))
	// The move-driven Effect lifetimes, replayed inline exactly as the
	// single-match Updated branch does (the raw events.Emit above bypasses
	// Engine.emit's own sweep point).
	e.effectMoveSweep(ev)
	e.finishSourceLifelinkLKI(ev, departing, link, controller)
	entryCopied := false
	for _, m := range matches {
		if m.repl.With == nil {
			continue
		}
		if bodyAbsorbed(absorbed, m) {
			// Its PutCounter|ETB$ True placement was folded into the move's
			// Pairs payload (engine/rules/entry_counters.go); running the body would
			// place the counters twice.
			continue
		}
		if entryCloneBody(m) {
			entryCopied = true
		}
		e.runEntryBody(e.replCtx(m, ev), &stored, m.repl.With)
	}
	if entryCopied {
		applyInheritedEntryReplacements(e, e.G, stored)
	}
	settleAuraEntry(e, &stored) // CR 303.4f, as in the single-match branch
	// Matched after every Updated body, as in the single-match branch.
	e.refreshEntryTriggerTables()
	e.checkTriggers(&stored, nil, 0, 0, false)
	if e.pending == nil && stored.Kind == events.MoveZone && stored.To == state.ZBattlefield {
		e.finishLandPlay(stored.Obj)
	}
	return stored, true
}

// soleEntryCopy is the index of the one candidate that has the object enter as
// a copy (CR 616.1c), -1 with none or several.
func soleEntryCopy(cands []replMatch) int {
	at := -1
	for i, m := range cands {
		if effects.IsCloneAPI(m.repl.With) {
			if at >= 0 {
				return -1
			}
			at = i
		}
	}
	return at
}

// moveAffectedPlayer is the CR 616.1 affected player of an object-carried
// event: its controller. The shared affected-player read of the Updated
// composition's pose and resume.
func (e *Engine) moveAffectedPlayer(ev events.Event) (state.PlayerID, bool) {
	o := e.G.Obj(ev.Obj)
	if o == nil || int(o.Controller) >= len(e.G.Players) {
		return 0, false
	}
	return o.Controller, true
}

// updatedBodyClass classifies one Updated replacement's With body for the
// commute check: "tap", "untap", "counter" (a PutCounter rider), or
// "other" for anything the classification cannot name.
// updatedNeutralBody reports whether one body in a ReplaceWith$ chain
// records an as-enters CHOICE without touching any characteristic another
// Updated body could reorder: a colour or type pick, a hand reveal -- the
// answer lands in the entering object's own record (ChosenColor,
// Remembered), so composing the record before or after a tap/untap/counter
// rider changes nothing. Any other API fails closed (the caller poses).
func updatedNeutralBody(sa *cards.SA) bool {
	return updatedNeutralBodySet.Has(sa.API)
}

func updatedBodyClass(m replMatch) string {
	body := m.repl.With
	if body == nil {
		return ""
	}
	// The class of a whole chain is the most order-sensitive member of it:
	// a Reveal whose SubAbility$ chain ends in a conditional Tap fights an
	// untap competitor as a tap does (the conditional depends only on the
	// chain's own recorded choice, but the conservative direction is to
	// pose). A chain of neutral recording bodies alone commutes with
	// everything ("record").
	tap, untap := false, false
	for sa := body; sa != nil; sa = sa.Sub {
		if updatedNeutralBody(sa) || selfShapeChoice(m.face, sa) {
			continue
		}
		switch sa.APIKind() {
		case cards.APITap:
			tap = true
		case cards.APIUntap:
			untap = true
		case cards.APIPutCounter:
			// Additive on a fresh entry: rides with anything.
		case cards.APIAnimate:
			// "enters as a Mutant in addition to its other types" (Master
			// Biomancer): a permanent added type on the entrant only, which
			// composes with any other body in either order. Any other
			// Animate (P/T, keywords, removals, a duration) stays "other".
			if !animateAddsTypesOnly(sa) {
				return "other"
			}
		default:
			return "other"
		}
	}
	switch {
	case tap && untap:
		// One chain tapping and untapping the same entry is order-sensitive
		// within itself; the conservative direction is to pose.
		return "other"
	case tap:
		return "tap"
	case untap:
		return "untap"
	default:
		return "record"
	}
}

// selfShapeChoice reports whether sa is an "as this enters, it becomes your
// choice of a 3/3 creature with flying, a 2/5 ..." choice (Corrupted
// Shapeshifter): every branch gives the entrant itself only a power, a
// toughness and keywords. It is no copy of another object (CR 616.1c), and
// its types and mana value stay, so taps, untaps and counters land the same
// permanent before or after it. A branch that adds a type (Primal Clay) is not
// one: the type can decide what else applies.
func selfShapeChoice(f *cards.Face, sa *cards.SA) bool {
	if f == nil || !effects.IsGenericChoiceAPI(sa) {
		return false
	}
	choices := strings.Split(sa.ParamStr(cards.PKChoices), ",")
	for _, name := range choices {
		sub := cards.ResolveSVar(f.SVars, strings.TrimSpace(name))
		if sub == nil || sub.Sub != nil || !effects.IsCloneAPI(sub) || sub.ParamStr(cards.PKDefined) != "Self" {
			return false
		}
		n := 1 // Defined$
		body := effects.CloneOf(sub)
		for _, set := range [...]bool{body.SetPower.Present, body.SetToughness.Present, len(body.AddKeywords) != 0, sub.HasParam(cards.PKSpellDescription)} {
			if set {
				n++
			}
		}
		if len(sub.Params) != n {
			return false
		}
	}
	return true
}

// animateAddsTypesOnly reports whether an Animate body only adds Types$ to
// the replaced entrant for good: Defined$ ReplacedCard, Duration$ Permanent,
// and no parameter beyond those, the chain link and the descriptions.
func animateAddsTypesOnly(sa *cards.SA) bool {
	const replacedCard, permanent = "ReplacedCard", "Permanent"
	if sa.ParamStr(cards.PKTypes) == "" || sa.ParamStr(cards.PKDefined) != replacedCard || sa.ParamStr(cards.PKDuration) != permanent {
		return false
	}
	n := 3
	if sa.HasParam(cards.PKSubAbility) {
		n++
	}
	if sa.HasParam(cards.PKSpellDescription) {
		n++
	}
	if sa.HasParam(cards.PKStackDescription) {
		n++
	}
	return len(sa.Params) == n
}

// entersUntappedApplies reports whether an "enters untapped" replacement applies
// to id's entry. An effect's "tapped" is the state the permanent would enter with,
// which the replacement modifies (CR 614.12), so that entry's replacements decide
// and the effect adds nothing. Forge taps the card ahead of its move for this reason.
func (e *Engine) entersUntappedApplies(id state.ObjID) bool {
	ev := events.Event{Kind: events.MoveZone, Obj: id, To: state.ZBattlefield}
	applies := false
	e.forEachReplacementSourceFor(replEventBits[cards.ReplMoved], func(src state.ObjID) {
		f := e.replacementFace(src, ev)
		if applies || f == nil {
			return
		}
		for i := range f.Repls {
			r := &f.Repls[i]
			if r.EventKind() == cards.ReplMoved && updatedBodyClass(replMatch{repl: r}) == "untap" && e.replacementMatches(*r, src, ev) {
				applies = true
				return
			}
		}
	})
	return applies
}

// updatedReplacementsCommute reports whether the all-Updated competition's
// bodies compose order-insensitively: taps, untaps and PutCounter riders
// touch disjoint or purely additive characteristics (two "enters tapped"
// bodies land the same state either order; two PutCounter riders add),
// while a tap and an untap fight over the same tapped bit and any body the
// classification cannot name is conservatively order-sensitive.
func updatedReplacementsCommute(matches []replMatch) bool {
	tap, untap := false, false
	for _, m := range matches {
		switch updatedReplacementsCommuteCodes.Code(string(updatedBodyClass(m))) {
		case updatedReplacementsCommuteTap:
			tap = true
		case updatedReplacementsCommuteUntap:
			untap = true
		case updatedReplacementsCommuteInert:
		default:
			return false
		}
	}
	return !(tap && untap)
}

// resumeUpdatedComposition continues a parked all-Updated competition: the
// original event is emitted once (the composeUpdatedReplacements preamble,
// exactly what a lone Updated replacement's applyReplacement arm does), the
// chosen body resolves, and the remaining candidates re-check their gates
// against the event as it now stands (CR 616.1e) before the composition
// either re-poses a live non-commuting remainder or finishes it in
// deterministic scan order. It returns the stored entry, or a Note while an
// order choice is still owed.
func (e *Engine) resumeUpdatedComposition(rc replChoice, selected int) events.Event {
	if !rc.emitted {
		departing, link, controller := e.captureSourceLifelinkLKI(rc.ev)
		// The fold, not a raw Emit: the original event may carry entry-
		// characteristic counter grants (engine/rules/entry_counters.go), which a
		// raw Emit would silently drop -- a walker entering under a parked
		// tap-vs-untap competition would land at zero loyalty. foldEntryMove
		// folds the grants with the move exactly as applyReplacement's
		// Updated arm does, and never re-runs the replacement dispatch (so
		// the just-answered competition cannot re-pose).
		stored := rc.ev
		absorbed := e.foldEntryMove(&stored, false)
		rc.absorbed = absorbed
		rc.stored = stored
		e.loop.observeFrom(&stored, e.damaging, len(e.G.Objs))
		// The move-driven Effect lifetimes, replayed inline exactly as the
		// synchronous composition does (see applyReplacement's Updated arm).
		e.effectMoveSweep(rc.ev)
		e.finishSourceLifelinkLKI(rc.ev, departing, link, controller)
		rc.emitted = true
	}
	chosen := rc.cands[selected]
	entryCopied := rc.entryCopied || entryCloneBody(chosen)
	if !bodyAbsorbed(rc.absorbed, chosen) {
		e.runEntryBody(e.replCtx(chosen, rc.ev), &rc.ev, chosen.repl.With)
	}
	rc.copyApplied = append(slices.Clone(rc.copyApplied), replIdentity(chosen))
	var remaining []replMatch
	for i, m := range rc.cands {
		if i == selected {
			continue
		}
		if entryCloneBody(chosen) && printedByAnother(m, rc.ev.Obj) {
			continue // matched afresh below
		}
		if e.replacementMatches(*m.repl, m.id, rc.ev) {
			remaining = append(remaining, m)
		}
	}
	if entryCloneBody(chosen) {
		for _, m := range e.entryMatchesAfterCopy(rc.ev) {
			if !slices.Contains(rc.copyApplied, replIdentity(m)) {
				remaining = append(remaining, m)
			}
		}
	}
	rc.entryCopied = entryCopied
	if i := soleEntryCopy(remaining); i >= 0 { // CR 616.1c again
		rc.cands = remaining
		return e.resumeUpdatedComposition(rc, i)
	}
	if p, ok := e.moveAffectedPlayer(rc.ev); ok && !e.G.Players[p].Lost &&
		len(remaining) > 1 && !updatedReplacementsCommute(remaining) {
		rc.cands = remaining
		e.replChoices = append([]replChoice{rc}, e.replChoices...)
		if e.pending == nil {
			e.askReplacementChoice(p)
		}
		return events.Event{Kind: events.Note, Obj: rc.ev.Obj, Player: rc.ev.Player,
			Text: "entry awaiting replacement-order choice"}
	}
	for _, m := range remaining {
		if bodyAbsorbed(rc.absorbed, m) {
			continue
		}
		if entryCloneBody(m) {
			entryCopied = true
		}
		e.runEntryBody(e.replCtx(m, rc.ev), &rc.ev, m.repl.With)
	}
	if entryCopied {
		applyInheritedEntryReplacements(e, e.G, rc.stored)
	}
	settleAuraEntry(e, &rc.stored) // CR 303.4f, as in the synchronous composition
	e.refreshEntryTriggerTables()
	e.checkTriggers(&rc.stored, nil, 0, 0, false)
	if e.pending == nil && rc.ev.Kind == events.MoveZone && rc.ev.To == state.ZBattlefield {
		e.finishLandPlay(rc.ev.Obj)
	}
	return rc.stored
}

// printedByAnother reports whether m is a printed line of a permanent other
// than the entrant (an Effect-created match carries a key).
func printedByAnother(m replMatch, entrant state.ObjID) bool {
	return m.key == "" && m.id != entrant
}

// entryMatchesAfterCopy lists the other permanents' Updated entry lines that
// match the entrant now that its copy applied, in scan order. The pre-move
// collection read the card as it was cast; CR 616.1f asks again after each
// replacement, so a Cursed Mirror that became a creature meets "creatures your
// opponents control enter tapped", and a copy of an uncrewed Vehicle doesn't.
func (e *Engine) entryMatchesAfterCopy(ev events.Event) []replMatch {
	var out []replMatch
	e.forEachReplacementSourceFor(replEventBits[cards.ReplMoved], func(id state.ObjID) {
		f := e.replacementFace(id, ev)
		if f == nil || id == ev.Obj {
			return
		}
		for i := range f.Repls {
			r := &f.Repls[i]
			if r.EventKind() == cards.ReplMoved && r.With != nil && r.ParamStr(cards.PKReplacementResult) == "Updated" &&
				e.replacementMatches(*r, id, ev) {
				out = append(out, replMatch{id: id, face: f, repl: r})
			}
		}
	})
	return e.dropAppliedReplacements(out)
}

var updatedNeutralBodySet = state.NewNameSet(
	"Reveal",
	"ChooseColor",
	"ChooseType",
	"ChooseNumber",
	"ChooseCard",
	"NameCard",
	"Cleanup",
	"Hideaway",
)

type updatedReplacementsCommuteCode uint16

const (
	updatedReplacementsCommuteTap updatedReplacementsCommuteCode = iota + 1
	updatedReplacementsCommuteUntap
	updatedReplacementsCommuteInert
)

var updatedReplacementsCommuteCodes = state.NewStrCodes(
	state.StrEntry[updatedReplacementsCommuteCode]{Key: "tap", Val: updatedReplacementsCommuteTap},
	state.StrEntry[updatedReplacementsCommuteCode]{Key: "untap", Val: updatedReplacementsCommuteUntap},
	state.StrEntry[updatedReplacementsCommuteCode]{Key: "counter", Val: updatedReplacementsCommuteInert},
	state.StrEntry[updatedReplacementsCommuteCode]{Key: "record", Val: updatedReplacementsCommuteInert},
)
