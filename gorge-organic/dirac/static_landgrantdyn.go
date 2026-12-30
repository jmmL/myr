package dirac

import (
	"math/bits"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// A land whose own ability makes a counted amount, under granted basic land
// types (CR 305.6, 605.3b): Ugin's Labyrinth's "{T}: Add {C}. If a card is
// exiled with it, add {C}{C} instead" with Omo's everything counter taps for
// its own {C} or {C}{C}, or for one mana of a basic type's colour. The amount
// is read as the source is priced (dynManaN), so there is a view per amount and
// granted colour set: at none the intrinsic abilities alone, at one the plain
// union of a plain land (prepLandGrant), at more the own-vs-intrinsic pair
// (static_landgrantalt.go).
//
// The views are no evaluated-amount layer (pcard.manaDyn off): the intrinsic
// abilities put the source in gorge's shared census at its battlefield
// position, and its own ability joins that unit (pay.AppendUnitAlt).

// DebugLandGrantDynOff is the mutation: a counted-amount land carries no such
// views, so the refusal is back.
var DebugLandGrantDynOff bool

// dynGrantAmts is how many amounts the views hold; a larger one stalls
// StallLandGrant (dynGrantView), never a silent truncation.
const dynGrantAmts = 8

// dynLandShape: card i is a land whose only mana ability is a plain {T} one
// making a counted amount of one colour.
func dynLandShape(t *kop.Table, g *genPrep, i int) bool {
	c := &t.Cards[i]
	if DebugLandGrantDynOff || c.Types&kop.TLand == 0 || g.manaVar(CardID(i)) < 0 ||
		g.flags[i]&(gfManaGate|gfFiltFee|gfManaDynPair|gfManaRefl) != 0 {
		return false
	}
	n := 0
	for j := range c.Abilities {
		a := &c.Abilities[j]
		if a.Kind != kop.AbMana || a.AFlags&kop.AfLatent != 0 {
			continue
		}
		n++
		if a.AFlags != kop.AfManaDynamic || a.ManaRestrict != 0 || a.ManaRider != kop.ManaRiderNone || a.Cost.Flags != kop.CostTap ||
			a.Cost.Mana.MV() != 0 || a.Cost.Mana.X != 0 || len(a.Prog) != 0 || bits.OnesCount8(uint8(a.ManaColors)&0x3f) != 1 {
			return false
		}
	}
	return n == 1
}

// prepLandGrantDyn builds the views of every land of the shape: per card
// dynGrantAmts amounts x 32 granted colour sets.
func prepLandGrantDyn(t *kop.Table, p *prep, g *genPrep) {
	if !g.blgOn {
		return
	}
	g.dynGrantIdx = make([]int16, len(t.Cards))
	for i := range t.Cards {
		g.dynGrantIdx[i] = -1
		if !dynLandShape(t, g, i) {
			continue
		}
		vi := int(g.manaVar(CardID(i)))
		g.dynGrantIdx[i] = int16(len(g.dynGrantPC) / (32 * dynGrantAmts))
		for n := 0; n < dynGrantAmts; n++ {
			for m := 0; m < 32; m++ {
				if n == 0 {
					g.dynGrantPC = append(g.dynGrantPC, intrinsicOnly(&p.cards[i], m))
					continue
				}
				v := g.varPC[vi+n]
				v.manaDyn = false
				v.blgFirst = uint8(bits.TrailingZeros8(uint8(v.manaCol)&0x3f)) + 1
				if n == 1 {
					v.manaCol |= kop.ColorMask(m)
					v.manaMulti = m != 0
				} else {
					v.altCol = uint8(m)
				}
				g.dynGrantPC = append(g.dynGrantPC, v)
			}
		}
	}
}

// dynGrantCovers: card i has the counted-amount views (the refusal's exception).
func dynGrantCovers(g *genPrep, i int) bool { return g.dynGrantIdx != nil && g.dynGrantIdx[i] >= 0 }

// dynGrantView is manaPCGen's view of the counted-amount land at sl (card c)
// under a granted basic type its own ability does not already make the colour
// of; nil when the card has no such views or the grant adds nothing.
func (s *State) dynGrantView(k *prep, sl Slot, c CardID) *pcard {
	g := k.gen
	if g.dynGrantIdx == nil || g.dynGrantIdx[c] < 0 {
		return nil
	}
	a := &k.t.Cards[c].Abilities[firstManaAb(&k.t.Cards[c])]
	m := s.blgMask(k, sl) &^ a.ManaColors & 0x1f
	if m == 0 {
		return nil
	}
	n := max(s.dynManaN(k, a, sl), 0)
	if n >= dynGrantAmts {
		s.capFull(StallLandGrant)
		return nil
	}
	return &g.dynGrantPC[(int(g.dynGrantIdx[c])*dynGrantAmts+n)*32+int(m)]
}

// blgPainOnly: card c's one mana ability is a painful {T} one of a single
// colour (Cephalid Coliseum's "{T}: Add {U}. This land deals 1 damage to you").
// Under a granted basic land type its intrinsic abilities are the free
// alternative and its own the planner's last resort, a painland's pair with the
// painful ability printed first (prepPainFirst).
func blgPainOnly(c *kop.CardDef, pc *pcard) bool {
	if DebugLandGrantPainOnlyOff || c.Types&kop.TLand == 0 || !pc.painOnly || pc.painLife || pc.manaAb < 0 || !pc.manaTap || pc.manaN > 1 ||
		bits.OnesCount8(uint8(pc.painCol)&0x3f) != 1 || pc.painN == 0 {
		return false
	}
	n := 0
	for j := range c.Abilities {
		if a := &c.Abilities[j]; a.Kind == kop.AbMana && a.AFlags&kop.AfLatent == 0 {
			n++
		}
	}
	return n == 1
}

// DebugLandGrantPainOnlyOff is the mutation: such a land is refused beside a
// granted basic land type again.
var DebugLandGrantPainOnlyOff bool

// painOnlyGrantView is base's view (blgPainOnly) under the granted colours m.
func painOnlyGrantView(base *pcard, m int) pcard {
	v := intrinsicOnly(base, m)
	v.painOnly = false
	return v
}
