package rules

import (
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/effects"
	"github.com/adams-shaun/gorge/engine/rules/pay"
	"github.com/adams-shaun/gorge/engine/state"
)

// The Adventure or the prototyped cast of a card an effect has a player cast as
// it resolves (cascade, discover, Amped Raptor, Crabomination).
//
// The player chooses as they cast the card (CR 715.3, 718.3), and only the
// chosen spell decides whether the cast is legal (CR 715.3a, 718.3a), so an
// effect that can't make the one cast can still make the other. The effect
// offers the card once; as the play begins, playFaceAsk asks which spell it is
// when both can be cast, and the play takes the only one otherwise.

// The ways to cast a card, as bits of queuedPlays.ways.
const (
	playWayFront uint8 = 1 << iota // as the card it is
	playWayFace                    // as its Adventure, or prototyped
)

// playFaceMode is the decision.FaceMode the card o can be cast in, with the face
// and the mana value of that spell; no card has two. ok is false for a card with
// none.
func playFaceMode(o *state.Object) (mode string, f *cards.Face, mv int32, ok bool) {
	if f := faceRouteFace(o, "adventure_alt"); f != nil {
		return "adventure_alt", f, f.ManaValue(), true
	}
	if f := faceRouteFace(o, "prototype"); f != nil {
		raw, _, _, _ := state.PrototypeParams(f)
		return "prototype", f, cards.ManaValueOfCost(raw), true
	}
	return "", nil, 0, false
}

// PlayFaceCastable is effects' optional playFaceHost read. A pure read.
func (e *Engine) PlayFaceCastable(p state.PlayerID, id state.ObjID, allowed func(f *cards.Face, mv int32) bool) bool {
	mode, f, mv, ok := playFaceMode(e.G.Obj(id))
	return ok && allowed(f, mv) && e.playModeLegal(p, id, mode, f, true)
}

// playModeLegal reports whether p may cast id in mode now, f being the face it
// shows (nil: its own): no effect prohibits it (CR 601.3), its own timing words
// hold and its targets can be chosen (CR 601.2c).
func (e *Engine) playModeLegal(p state.PlayerID, id state.ObjID, mode string, f *cards.Face, free bool) bool {
	if f == nil {
		f = e.G.Obj(id).Face()
	}
	return e.offerAsFace(id, f, func() bool {
		return spellCastWindowOK(e, p, id, f.SpellAbility()) && !e.playRestricted(p, id, mode, free) &&
			(f.SpellAbility() == nil || e.castTargetsAvailable(p, id, f.SpellAbility()))
	})
}

// playRestricted reports whether an effect prohibits p's cast of id, showing the
// face it is cast with, in mode. A free or PlayCost$ cast announces no {X} (CR
// 107.3b fixes it at 0), so CR 601.3a's X lookahead applies only to one that pays
// its mana cost.
func (e *Engine) playRestricted(p state.PlayerID, id state.ObjID, mode string, free bool) bool {
	statics := e.activeStatics("CantBeCast")
	switch {
	case mode == "prototype":
		return e.castRestrictedCostPrototype(statics, p, id, Cost{}, nil)
	case free:
		return e.castRestrictedCost(statics, p, id, Cost{}, nil)
	}
	return e.castRestrictedPrinted(statics, p, id, nil)
}

// playWays is the ways to cast id that the Play sa's own filter allows.
func playWays(e *Engine, ctx *effects.Ctx, sa *cards.SA, id state.ObjID) uint8 {
	o := e.G.Obj(id)
	_, f, mv, ok := playFaceMode(o)
	if !ok {
		return playWayFront
	}
	var ways uint8
	if effects.PlayAllowsCard(ctx, sa, o.Face()) {
		ways = playWayFront
	}
	if effects.PlayAllowsFace(ctx, sa, f, mv) {
		ways |= playWayFace
	}
	return ways
}

// playModes is the modes q's play of id can be cast in, of ways: those that are
// legal and whose alternative cost can be paid, or else the first that is legal,
// whose cost beginPlayAs then declines. It is empty when only a spell that cannot
// be cast any more was allowed.
func (e *Engine) playModes(q *queuedPlays, id state.ObjID, ways uint8) []string {
	o := e.G.Obj(id)
	face, f, mv, ok := playFaceMode(o)
	if !ok || ways&playWayFace == 0 || q.copyCard || ways&playWayFront != 0 && o.Face().IsLand() { // (a play of the land is not a cast to choose)
		return []string{""}
	}
	var legal, payable []string
	free := q.free || q.playCost != ""
	try := func(mode string, f *cards.Face, mv int32) {
		if e.playModeLegal(q.player, id, mode, f, free) {
			legal = append(legal, mode)
			if q.free || q.playCost == "" || e.playCostPayable(q.player, id, f, mv, q.playCost) {
				payable = append(payable, mode)
			}
		}
	}
	if ways&playWayFront != 0 {
		try("", o.Face(), o.Face().ManaValue())
	}
	try(face, f, mv)
	switch {
	case len(payable) > 0:
		return payable
	case len(legal) > 0:
		return legal[:1]
	case ways&playWayFront == 0:
		return nil
	}
	return []string{""}
}

// playCostPayable reports whether p can pay a Play's PlayCost$ for id cast as f
// with mana value mv, apart from its mana, as beginPlayAs checks it.
func (e *Engine) playCostPayable(p state.PlayerID, id state.ObjID, f *cards.Face, mv int32, token string) bool {
	return e.offerAsFace(id, f, func() bool {
		c, ok := pricePlayCostAt(f, mv, token)
		return ok && pay.NonManaCastable(asPayer(e), p, id, c, false, "") && c.Life <= e.G.Players[p].Life
	})
}

// optPlayFace is the Option.Kind of playFaceAsk's answers.
const optPlayFace = "castface"

// playFaceAsk asks which of modes q's play of id is cast in. An answer's Amount
// is 0 for the card as it is and 1 for its other spell.
func (e *Engine) playFaceAsk(q *queuedPlays, id state.ObjID, modes []string) {
	as := *q
	as.ids, as.ways = nil, nil
	e.cast = e.newCast(q.player, id, e.G.Obj(id).Zone, "play", -1)
	e.cast.playFaces, e.cast.playAs = modes, &as
	d := &decision.Decision{Player: q.player, Kind: decision.KChoose, Min: 1, Max: 1,
		Prompt: "Choose how to cast " + e.targetName(id), Source: id}
	for i, mode := range modes {
		label := "Cast " + e.G.Obj(id).Face().Name
		if mode != "" {
			_, f, _, _ := playFaceMode(e.G.Obj(id))
			label = "Cast " + f.Name
			if mode == "prototype" {
				label += " (prototype)"
			}
		}
		d.Options = append(d.Options, decision.Option{Index: i, Kind: optPlayFace, Label: label, Amount: i})
	}
	e.choosing = chooseCast
	e.ask(d)
}

// answerPlayFace begins the play playFaceAsk parked, in the way chosen.
func (e *Engine) answerPlayFace(pc *pendingCast, n int) {
	if n < 0 || n >= len(pc.playFaces) {
		n = 0
	}
	id, mode, q := pc.card, pc.playFaces[n], pc.playAs
	e.cast = nil
	e.playOne(q, id, mode)
}

// PlayFaceAsk reports whether the pending decision is playFaceAsk's.
func (e *Engine) PlayFaceAsk() bool {
	d := e.Pending()
	return d != nil && d.Kind == decision.KChoose && len(d.Options) > 0 && d.Options[0].Kind == optPlayFace
}
