package rules

import (
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/state"
)

// faceprobe.go: pricing an alternate-face cast offer AS the face it casts.
//
// Every alternate-face cast route (adventure_alt, adventure_recast, room_alt,
// split_alt, aftermath, omen_alt) is consumed by beginCast, which emits a FlipFace to
// the chosen face BEFORE the ordinary cast transaction. From that point on
// every cost reader -- the CR 601.2f cost-modifier gates (a RaiseCost's
// ValidCard$ Card.nonCreature, a ValidSpell$ type/cmc/colour read), the
// commander tax, the card's own self statics -- sees the FLIPPED face,
// because o.Face() is Faces[FaceIdx].
//
// The offer walk used to price those routes with the flipped face's printed
// cost but the object still showing its CURRENT face, so every modifier that
// reads the card's characteristics matched the wrong face. Measured: an
// Adventure creature in hand (Order of Midnight // Alter Fate) under Thalia,
// Guardian of Thraben's "noncreature spells cost {1} more" was offered its
// Alter Fate cast at {1}{B} (the Creature front is not taxed), and the cast
// flow -- reading the flipped Sorcery face -- charged {2}{B}, found it
// unpayable and reversed it (CR 733.1). Nothing changed, so the same offer
// came back and the bot picked it forever (a botbench livelock).
//
// offerAsFace answers the offer question the way the cast will: it points
// the object at the face the cast flips to for the duration of fn and puts
// it back before returning. This is a scoped READ, not a state change: the
// offer walk is a pure read (it emits no event), nothing can observe the
// probed face after the call, and the face the object shows afterwards is
// byte-identical to before -- so the log, the hash chain and replay are
// untouched. The walk's Derived memo (derivedmemo.go) is keyed on the board
// and would otherwise serve (or record) this object's characteristics under
// the wrong face, so it is bypassed for the probe; if anything inside fn
// opened a fresh memo generation, the walk's generation is bumped again on
// the way out so no probed-face entry is ever served after the restore.
func (e *Engine) offerAsFace(id state.ObjID, face *cards.Face, fn func() bool) bool {
	o := e.G.Obj(id)
	if o == nil || o.Card == nil || face == nil {
		return false
	}
	idx := -1
	for i, f := range o.Card.Faces {
		if f == face {
			idx = i
			break
		}
	}
	if idx < 0 {
		// Not one of the object's own faces: nothing to point it at, so price
		// against the live face exactly as before.
		return fn()
	}
	if int(o.FaceIdx) == idx {
		return fn()
	}
	end, prevFace := e.openCardProbe(), o.FaceIdx
	o.SetFaceIdx(uint8(idx))
	defer func() {
		o.SetFaceIdx(prevFace)
		end()
	}()
	return fn()
}

// probeUncached runs fn, which changes an object with no event and puts it back
// before it returns, with the caches of derived characteristics out of the way
// (openCardProbe): none is served inside fn, and nothing read there outlives it.
func (e *Engine) probeUncached(fn func() bool) bool {
	defer e.openCardProbe()()
	return fn()
}

// openCardProbe readies the caches for a scoped read of a card under other
// characteristics than its own (offerAsFace, openBestowProbe): the caller changes
// the card after the call, and restores it before it calls end.
func (e *Engine) openCardProbe() (end func()) {
	// Bring the log-head-keyed layer caches (active()'s list and the
	// staticEffects memo under it, the layer-4 type table; layercache.go) up
	// to date BEFORE the change: the probe emits nothing, so they are then hits
	// throughout it, and a first build can never happen inside it and outlive
	// it carrying the probed characteristics.
	_ = e.active()
	e.refreshDerivedTypes()
	prevDepth, prevGen := e.derivedMemoDepth, e.derivedMemoGen
	e.derivedMemoDepth = 0
	// The object classes (walk_objclass.go) cache nothing read under the
	// change, whose fingerprint would outlive it.
	e.offerProbeDepth++
	// The change is a no-event write the cross-walk memo cannot see (it keys on
	// activeBuildSeq, which it does not move): retire every entry at
	// both edges so a live entry is never served inside the probe and a
	// probed entry never outlives it.
	e.retireCrossWalkMemo()
	return func() {
		e.offerProbeDepth--
		e.derivedMemoDepth = prevDepth
		e.retireCrossWalkMemo()
		if e.derivedMemoGen != prevGen {
			e.derivedMemoGen++
		}
	}
}

// faceHasCostStatics reports whether f carries a cost-modifier static
// (RaiseCost/ReduceCost/SetCost/OptionalCost) -- the only case in which the
// walk's cached cost-static collection, built with the object at its live
// face, differs from one built with the object at f.
func faceHasCostStatics(f *cards.Face) bool {
	if f == nil {
		return false
	}
	for _, st := range f.Statics {
		if costStaticModes[st.ModeKind()] {
			return true
		}
	}
	return false
}

var costStaticModes = [cards.StaticModeCount]bool{
	cards.StaticRaiseCost:    true,
	cards.StaticReduceCost:   true,
	cards.StaticSetCost:      true,
	cards.StaticOptionalCost: true,
}
