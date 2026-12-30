package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// An enters trigger that also names the zone the permanent came from: Forge's
// Mode$ ChangesZone | Origin$ Graveyard | Destination$ Battlefield ("when a
// creature enters, if it entered from your graveyard": Grist, Voracious
// Larva). It is a TrigETB whose Trigger.From is the graveyard; the entrant's
// last entry in the turn's entered ledger is the move that fired the event.

// DebugETBFromAny (TestMH3MissingMutations): the trigger fires whatever zone
// the permanent entered from.
var DebugETBFromAny bool

// etbFromOK reports an enters trigger t whose origin the permanent at sl
// entered from. Any other event with an origin is not this one (false).
//
//go:noinline
func (s *State) etbFromOK(t *kop.Trigger, sl Slot) bool {
	return t.Event == kop.TrigETB && sl != NoSlot && (s.enteredFrom(s.perms[sl].obj, t.From) || DebugETBFromAny)
}

// tableHasETBFrom reports a table with such a trigger, which makes it record
// the entered ledger.
func tableHasETBFrom(t *kop.Table) bool {
	for i := range t.Cards {
		for j := range t.Cards[i].Abilities {
			if tr := &t.Cards[i].Abilities[j].Trig; tr.Event == kop.TrigETB && tr.From == kop.ZoneGraveyard {
				return true
			}
		}
	}
	return false
}
