package dirac

// Laid over the engine by tools/direct_cards (private top/main).

import "github.com/adams-shaun/gorge/dirac/kop"

// ScenTapLands taps every land seat p controls except but, the card the test asks about. A card test counts the mana it floats, and the bot's menu counts the lands that
// could pay as well: a play that must NOT be offered yet is judged with the lands out of the way.
func (s *State) ScenTapLands(p uint8, but Obj) {
	k := s.k()
	for i := range s.objs {
		if o := &s.objs[i]; Obj(i) != but && o.zone == kop.ZoneBattlefield && o.slot != NoSlot && s.perms[o.slot].ctrl == p &&
			s.typesAt(k, o.slot)&kop.TLand != 0 {
			s.perms[o.slot].flags |= pfTapped
			s.touchSl(o.slot)
		}
	}
}

// ScenPlacesShields reports whether any card of the game can place a shield counter; without one the engine reads none.
func (s *State) ScenPlacesShields() bool { return s.k().gen != nil && s.k().gen.anyRepl&rbShield != 0 }

// ScenDredge names the graveyard cards that a "dredge or draw" ask offers seat p, in the options' order.
func (s *State) ScenDredge(p uint8) []Obj {
	var buf [dredgeMaxCands]Obj
	return buf[:s.dredgeCands(s.k(), p, &buf)]
}
