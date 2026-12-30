package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Count$Adamant_<n>.Colorless on a card's own cast trigger ("when you cast
// this spell, if {C} was / wasn't spent to cast it": Wumpus Aberration,
// Drowner of Truth; gorge effects/count_body_heads.go evalAdamantBranch reads
// the cast's colourless units). stackEntry.spc has no room for a sixth
// count, so the cast's {C} units ride a cold per-object byte (saturating at
// 3), stamped by the payment for the spell being built and cleared when the
// card is cast again (beginCast). fireSelfCast binds the count into the
// queued trigger's x as evokeEnter does for a self-ETB trigger, and the
// recheck at resolution reads the bound count (exAdamant).

var coldSpentC = newCold[uint8]("spentC", func(g *genPrep) int {
	if g.anyAdamantC {
		return MaxObj
	}
	return 0
})

// prepAdamantC sets genPrep.anyAdamantC for a table with a colourless Adamant read.
func prepAdamantC(t *kop.Table, g *genPrep) {
	for i := range t.Exprs {
		if x := &t.Exprs[i]; x.Kind == kop.ExAdamant && x.N&7 == kop.AdamantColorless {
			g.anyAdamantC = true
		}
	}
}

// spentCClear forgets o's colourless units (a card cast again).
func (s *State) spentCClear(o Obj) {
	if r := coldSpentC.of(s); int(o) < len(r) {
		r[o] = 0
	}
}

// spentCAdd adds d colourless units to the spell being built.
func (s *State) spentCAdd(d int) {
	b := s.bld()
	if r := coldSpentC.of(s); d > 0 && b.e.kind == seSpell && int(b.e.obj) < len(r) {
		r[b.e.obj] = uint8(min(int(r[b.e.obj])+d, 3))
	}
}

// spentC is o's colourless units spent to cast it.
func (s *State) spentC(o Obj) int {
	if r := coldSpentC.of(s); int(o) < len(r) {
		return int(r[o])
	}
	return 0
}

// adamantCount is the cast-time count ExAdamant x reads for spell e.
func (s *State) adamantCount(x *kop.Expr, e *stackEntry) int {
	if x.N&7 == kop.AdamantColorless {
		return s.spentC(e.obj)
	}
	return spcCount(e.spc, uint(x.N&7))
}

// bindSelfCastAdamant binds the Adamant count into the self cast triggers
// fireSelfCast queued from pending index np on.
func (s *State) bindSelfCastAdamant(k *prep, e *stackEntry, np uint16) {
	for i := int(np); i < int(s.npend); i++ {
		pt := &s.pend[i]
		if pt.obj != e.obj || pt.ab >= abCascade {
			continue
		}
		if x, ok := abAdamantOf(k.t, &k.t.Cards[pt.card].Abilities[pt.ab]); ok {
			pt.x = objWord(s.adamantCount(x, e))
		}
	}
}
