package rules

import (
	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// queuedPlays is the not-yet-begun remainder of one answered Play (Etali,
// Primal Storm's Amount$ All "cast any number of spells from among them"),
// with the riders every card of that answer is begun under.
type queuedPlays struct {
	player           state.PlayerID
	ids              []state.ObjID
	free             bool
	playCost         string
	replaceGraveyard bool
	copyCard         bool
	// manaConversion is the Play SA's ManaConversion$ rider, copied onto
	// each card the Play casts (Forge PlayEffect's per-spell grant).
	manaConversion string
	// imprintOn is the ImprintPlayed$ True source (0 = no imprint): every
	// card the play actually begins is imprinted on it.
	imprintOn state.ObjID
	// ways holds, for each of ids, the ways to cast it that the Play's own
	// filter allows (playWayFront, playWayFace).
	ways []uint8
}

func (q *queuedPlays) clone(m *cloneRemap) *queuedPlays {
	if q == nil {
		return nil
	}
	c := *q
	c.ids = append([]state.ObjID(nil), q.ids...)
	c.ways = append([]uint8(nil), q.ways...)
	return &c
}

// runPlays begins q's cards in order. A cast that parks on its own question
// (e.cast still in flight, a pending decision, or a suspended resolution)
// stops the walk; q stays in e.queuedPlays while it still holds cards to
// begin or a parked continuation. It reports whether any card was begun.
func (e *Engine) runPlays(q *queuedPlays) bool {
	begun := false
	for len(q.ids) > 0 {
		id := q.ids[0]
		way := q.ways[0]
		q.ids, q.ways = q.ids[1:], q.ways[1:]
		begun = true
		switch modes := e.playModes(q, id, way); len(modes) {
		case 0:
			e.emit(events.Event{Kind: events.Note, Player: q.player, Obj: id, Text: "the play found no spell to cast"})
		case 1:
			e.playOne(q, id, modes[0])
		default:
			e.playFaceAsk(q, id, modes) // may be answered in place
		}
		if e.Suspended() || e.cast != nil || e.pending != nil {
			break
		}
	}
	if len(q.ids) > 0 {
		e.queuedPlays = q
	} else {
		e.queuedPlays = nil
	}
	return begun
}

// playOne begins the play of card id under q's riders, cast in mode (playModes;
// "" is the card as it is), and imprints it when q says so and it began.
func (e *Engine) playOne(q *queuedPlays, id state.ObjID, mode string) {
	from := state.Zone(0)
	if o := e.G.Obj(id); o != nil {
		from = o.Zone
	}
	mint := e.G.NextID
	e.beginPlayAs(q.player, id, mode, q.free, q.playCost, q.replaceGraveyard, q.copyCard, q.manaConversion)
	if played, pfrom := e.playedObject(q.copyCard, id, from, mint); q.imprintOn != 0 && played != 0 && pfrom.Valid() {
		if o := e.G.Obj(played); o != nil && o.Zone != pfrom {
			e.emit(events.Event{Kind: events.Imprint, Obj: q.imprintOn,
				IDs: []state.ObjID{played}})
		}
	}
}

// playedObject names the object a Play began and the zone it is judged to
// have left. A CopyCard$ play casts the copy beginPlay minted (id mint, first
// in ZLibrary), not the offered original, which deliberately stays put
// (Forge's PlayEffect imprints the copy). It is 0 when no copy was minted.
func (e *Engine) playedObject(copyCard bool, id state.ObjID, from state.Zone, mint state.ObjID) (state.ObjID, state.Zone) {
	if !copyCard {
		return id, from
	}
	if o := e.G.Obj(mint); o != nil && o.IsCopy {
		return mint, state.ZLibrary
	}
	return 0, 0
}

// startQueuedPlay drains e.queuedPlays before priority, the suspendedCasts
// shape (engine/rules/turn.go): once the parked cast that stopped
// runPlays has completed and nothing is pending, the next chosen card is
// begun; when none is left, the parked resolution continuation resumes.
func (e *Engine) startQueuedPlay() bool {
	q := e.queuedPlays
	if q == nil || e.cast != nil || e.pending != nil || e.Suspended() {
		return false
	}
	if len(q.ids) > 0 {
		e.runPlays(q)
		return true
	}
	e.queuedPlays = nil
	return true
}
