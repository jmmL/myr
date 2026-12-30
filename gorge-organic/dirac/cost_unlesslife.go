package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// DebugUnlessLifeUnchecked is the mutation: the life of a mana-and-life cost
// is paid without a second look.
var DebugUnlessLifeUnchecked bool

// unlessLifeShort reports whether p can no longer pay the life part of the
// mana-and-life cost being paid (Ripples of Undeath's {1} and 3 life) now that
// its mana abilities have been activated: a painland's damage at 3 life leaves
// 2, and a player can't pay more life than they have (CR 119.4). The offer was
// priced before the taps. gorge's window then never closes as payable: it goes
// on tapping what is left, the mana stays in the pool and nothing is paid.
func (s *State) unlessLifeShort(k *prep, p uint8) bool {
	if DebugUnlessLifeUnchecked || !s.res.active || s.res.ask != raGenPay || s.g.pickZ != kop.PayMana {
		return false
	}
	prog := s.prog(k)
	if int(s.res.pc) >= len(prog) {
		return false
	}
	in := &prog[s.res.pc]
	if in.Op != kop.OpUnlessPaid && in.Op != kop.OpUnlessSwitched || in.C&0xF != kop.PayMana {
		return false
	}
	life := kop.PayManaLife(in.F)
	return life != 0 && s.payLife(k, p) < life
}
