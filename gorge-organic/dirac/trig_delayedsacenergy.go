package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// DebugDelayedPriceGone is the mutation: a token that left before the end step
// is priced at nothing.
var DebugDelayedPriceGone bool

// delayedPriceInstr reports whether in sacrifices many remembered objects unless
// their mana value is paid.
func delayedPriceInstr(in *kop.Instr) bool {
	return in.Op == kop.OpExt && kop.ExtOp(in.A.N) == kop.ExtSacDelayed && in.C&1 != 0 // seat-ok: the many-object flag
}

// prepLeftMV sets anyLeftMV.
func prepLeftMV(t *kop.Table, g *genPrep) {
	for i := range t.Cards {
		for j := range t.Cards[i].Abilities {
			for x := range t.Cards[i].Abilities[j].Prog {
				if delayedPriceInstr(&t.Cards[i].Abilities[j].Prog[x]) {
					g.anyLeftMV = true
					return
				}
			}
		}
	}
}

// coldLeftMV is the mana value each object had as it last left the battlefield,
// plus one (0 = it never left). Its card can't tell: the token copy of a face-down
// creature has none (CR 708.2a), the copy of a Copycrook that copied a two-drop has
// two (CR 707.2). Only a table with a delayed price reads it.
var coldLeftMV = newCold[uint8]("leftMV", func(g *genPrep) int {
	if g.anyLeftMV {
		return MaxObj
	}
	return 0
})

// leftMVDepart records the mana value of o, leaving the battlefield from sl
// (removePerm's one call).
func (s *State) leftMVDepart(k *prep, sl Slot, o Obj) {
	if k.gen == nil || !k.gen.anyLeftMV {
		return
	}
	mv := 0
	if !s.faceDownAt(k, o) {
		mv = s.objMV(k, s.cardAt(sl), o)
	}
	coldLeftMV.of(s)[o] = uint8(min(mv, 254)) + 1
}

// delayedManyMV is the total mana value of the objects a many-object delayed
// program remembers (kop.DpMany; gorge TriggerRemembered$CardManaCost): the
// price of keeping the tokens Satya, Aetherflux Genius made. A token that left
// the battlefield keeps the mana value it had there (CR 608.2h; coldLeftMV).
//
//go:noinline
func (s *State) delayedManyMV(k *prep, ctx evalCtx) int {
	if ctx.e == nil {
		return 0
	}
	left := coldLeftMV.of(s)
	n := 0
	for i := 0; i < 4; i++ {
		o, _ := ctx.e.dpManyCarrier(i)
		switch {
		case o == NoObj:
		case s.objs[o].zone != kop.ZoneBattlefield && int(o) < len(left) && left[o] != 0:
			n += int(left[o]) - 1
		default:
			n += s.refObjMV(k, kop.RefDelayedRemembered, o, ctx)
		}
	}
	return n
}
