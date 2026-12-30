package dirac

// restrGrantTap reports whether sl's {T} mana is a granted ability with a
// spend restriction (Clement, the Worrywort's "Frogs you control have {T}:
// Add {G} or {U}. Spend this mana only to cast a creature spell" on a Three
// Tree Mascot, a changeling). The filter search's free answer at a gap adds
// plain mana, so such a source is no free answer there: its tap is the grant
// route's (otherGrant), whose mana floats restricted, and a fee (the
// Mascot's own {1}: Add one mana of any color) cannot spend it (CR 106.6:
// the restricted mana pays only a creature spell). Taking the plain answer
// let the Mascot's fee be paid with creature-only mana, offered Salvation
// Swan's {3}{W} with no white source, and the payment panicked "autopay
// found no plan" (exp 234 replay record 5).
func (s *State) restrGrantTap(k *prep, sl Slot) bool {
	g := k.gen
	if g == nil || len(g.grantRestr) == 0 || !s.grantMay(k, sl) || s.ownManaUsable(k, sl) {
		return false
	}
	gi := s.grantIdx(k, sl)
	return gi >= 0 && gi < len(g.grantRestr) && g.grantRestr[gi] != 0
}
