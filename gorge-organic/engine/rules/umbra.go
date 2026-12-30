package rules

import (
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/effects"
	"github.com/adams-shaun/gorge/engine/state"
)

// Umbra armor (CR 702.89). The keyword is a static replacement property, the
// same class as Protection or Indestructible (engine/cards/keywords.go's doc: such
// keywords are NOT expanded — rules reads them directly), so there is no
// expansion here: effects.ReplaceUmbraArmor consults the bearer's attached
// Auras through the method below at the three destruction choke points
// (engine/effects/zone.go's effDestroy and effDestroyAll, engine/rules/sba.go's
// lethal-damage sweep).

// UmbraArmorAuras implements effects.Host: the Auras attached to bearer id
// whose DERIVED keyword set carries "Umbra armor", in the deterministic
// AliveFrom(0) × battlefield-slice scan hasAttachmentOfKind uses (never a
// map, so a replay reproduces the same order). Derived, never the printed
// face: the layer-6 grants (Umbra Mystic's "Auras attached to permanents you
// control have umbra armor", Dog Umbra's conditional self-grant) must be
// seen.
func (e *Engine) UmbraArmorAuras(id state.ObjID) []state.ObjID {
	var out []state.ObjID
	for _, p := range e.G.AliveFrom(0) {
		for _, sid := range e.G.Zone(state.ZBattlefield, p) {
			s := e.G.Obj(sid)
			if s == nil || s.AttachedTo != id {
				continue
			}
			if e.hasKeywordH(sid, kwhUmbraArmor) {
				out = append(out, sid)
			}
		}
	}
	return out
}

// umbraChoiceMayAsk is the resolution kernel's board gate for the choice
// among umbra Auras and a shield counter: two or more Auras on the battlefield
// carry the keyword, or one is attached to a permanent with a shield counter.
func (e *Engine) umbraChoiceMayAsk() bool {
	n := 0
	for _, p := range e.G.AliveFrom(0) {
		for _, id := range e.G.Zone(state.ZBattlefield, p) {
			if o := e.G.Obj(id); o != nil && o.AttachedTo != 0 && e.hasKeywordH(id, kwhUmbraArmor) {
				if h := e.G.Obj(o.AttachedTo); h != nil && h.Counter("SHIELD") > 0 {
					return true
				}
				n++
			}
		}
	}
	return n > 1
}

// umbraPick is an answered choice of the umbra Aura destroyed in bearer's
// place in the state-based check now being made.
type umbraPick struct{ bearer, aura state.ObjID }

func (e *Engine) umbraPickFor(bearer state.ObjID) state.ObjID {
	for _, p := range e.umbraPicks {
		if p.bearer == bearer {
			return p.aura
		}
	}
	return 0
}

// askUmbraSBA poses the next choice this state-based check's lethal-damage
// casualties owe (CR 616.1; the active player's first, CR 101.4), and reports
// whether the check must wait. Nothing of the check has been performed: the
// answer makes it again with the choice recorded. A casualty whose choice
// can't be posed now waits for a later check.
//
// The check's own losses count: they are made in the same event (CR 704.3), so
// a player losing in it chooses nothing (CR 800.4a), and a check whose losses
// end the game (CR 104.2a) asks nobody.
func (e *Engine) askUmbraSBA(b *sbaBatch) bool {
	if e.gameEndsWith(b) {
		return false
	}
	p := e.G.Active
	for range e.G.AliveFrom(0) {
		for i, c := range b.dead {
			o := e.G.Obj(c.id)
			if c.text != "lethal damage" || o == nil || o.Controller != p || b.loses(p) || e.umbraPickFor(c.id) != 0 {
				continue
			}
			auras := effects.UmbraChoiceOwed(e, c.id, true, false)
			if auras == nil {
				continue
			}
			if e.pending != nil || e.choosing != chooseNone {
				e.sbaUnquiet = true
				b.dead = append(b.dead[:i:i], b.dead[i+1:]...)
				return false
			}
			e.sbaUnquiet = true
			e.umbraBearer = c.id
			e.choosing = chooseUmbra
			e.ask(effects.UmbraDecision(e, c.id, auras))
			return true
		}
		p = e.G.NextAlive(p)
	}
	return false
}

// readUmbraSBA records, before the check's losses are made, the first umbra Aura
// of each casualty nobody chose for: a player who loses in the check takes their
// Auras off the battlefield, but the destruction is of the same event
// (CR 704.3), so the Aura still replaces it.
func (e *Engine) readUmbraSBA(b *sbaBatch) {
	for _, c := range b.dead {
		if c.text != "lethal damage" || e.umbraPickFor(c.id) != 0 {
			continue
		}
		if auras := e.UmbraArmorAuras(c.id); len(auras) != 0 {
			e.umbraPicks = append(e.umbraPicks, umbraPick{bearer: c.id, aura: auras[0]})
		}
	}
}

// umbraAnswer records an answered askUmbraSBA; the next check performs it.
func (e *Engine) umbraAnswer(d *decision.Decision, in decision.Intent) {
	if chosen := d.Chosen(in); len(chosen) == 1 {
		e.umbraPicks = append(e.umbraPicks, umbraPick{bearer: e.umbraBearer, aura: chosen[0].Obj})
	}
	e.umbraBearer, e.choosing = 0, chooseNone
	if !e.Suspended() && e.cast == nil && e.Pending() == nil {
		e.checkStateBased()
	}
	e.Advance()
}

// chooseUmbra is the flow of askUmbraSBA's decision.
const chooseUmbra chooseFor = 56

func init() {
	// The printed keyword is now read: the 15 corpus carriers (the umbra
	// cycle) stop being unsupported in the coverage census.
	effects.RegisterNonAPI("kw:Umbra armor")
}
