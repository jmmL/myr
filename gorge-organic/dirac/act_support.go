package dirac

import (
	"github.com/adams-shaun/gorge/dirac/kop"
)

// --- support (CR 701.41a) ---
//
// gorge putCounterSupport: Support$ N is ONE counter (CounterType$, default
// P1P1) on each of up to N TARGET creatures (Creature.+Other for a permanent's
// ability, Creature for an instant or sorcery), any controller, announced as
// the spell is cast, the ability activated or the trigger put on the stack
// (gorge SupportTargetSA). kgen lowers a 0..N target slot, so the kernel only
// puts the counters here; there is no resolution pick. OpSupport's remove form
// (C&0x200, ctr_removechoices.go) does pick, under raGenSupport.

// supportOptions lists the remove form's picks and Done.
func (s *State) supportOptions(k *prep, in *kop.Instr, d *Decision) {
	s.rmctrOptions(k, in, d) // ctr_removechoices.go
}

// support is OpSupport; false: suspended on the remove form's pick.
func (s *State) support(k *prep, in *kop.Instr) bool {
	if in.C&0x200 != 0 {
		return s.rmctrStart(k, in) // ctr_removechoices.go
	}
	s.supportAnnounced(k, in)
	return true
}

// supportAnnounced puts one counter of C&0xFF on the CURRENT target of Obj's
// slot. A slot holding
// several announced targets runs this instruction once per target (the
// generic each-target loop, interp_gen.go), exactly as the ordinary
// OpPutCounter does; the loop also brackets the placements as one counter
// action. objRef returns NoSlot for a target that is no longer a legal
// battlefield object (CR 608.2b).
func (s *State) supportAnnounced(k *prep, in *kop.Instr) {
	n := int(s.value(k, in.A))
	if n <= 0 {
		return
	}
	sl := s.objRef(k, in.Obj)
	if sl == NoSlot {
		return
	}
	old := s.ctrAllBatchOpen() // one action across the targets (trig_counteraddedall.go)
	s.bolsterPut(k, sl, int(in.C&0xFF), 1)
	s.ctrAllBatchClose(old)
}

// answerSupport applies one pick (or Done) of the remove form's ask.
func (s *State) answerSupport(k *prep, a Action) {
	s.answerRmctr(k, &s.prog(k)[s.res.pc], a)
}
