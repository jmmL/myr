package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// PutCounter's up-to-N Choices$ pick (gorge counters_put.go
// putCounterChooseTitled with ChoiceAmount$ N and MinChoiceAmount$ 0;
// Suppression Ray's "choose up to that many creatures tapped this way"): an
// OpChooseCard ChooseCardAmountOpt with B bit 4, then the OpPutCounter on
// RefChosen. gorge evaluates CounterNum$ first and does nothing at <= 0;
// the most picks is N clamped to the pool; with no pick allowed (an empty pool
// included) it asks nothing; otherwise, one candidate or many, one KChoose Min 0 / Max N (counter_pick), which the kernel asks
// as one pick at a time with Done (applyChooseCard's counted arm). Each
// chosen permanent then takes the counters in pick order
// (putCounterPickApply).

// putCounterPickN poses the pick, or takes it unasked.
func (s *State) putCounterPickN(k *prep, in *kop.Instr, p, base uint8) (ok, done bool) {
	s.g.nchosen = 0
	if s.value(k, s.prog(k)[int(s.res.pc)+1].A) <= 0 {
		return true, true
	}
	s.chooseCardAmountReset(k, in)
	n := s.cardCandsBaseEx(k, in.F, p, base, nil, false)
	if int(s.res.left) > n {
		s.res.left = uint8(n)
	}
	if s.res.left == 0 {
		return true, true
	}
	s.res.ask, s.res.askP = raGenChooseCard, p
	return false, true
}

// putCounterChosen is OpPutCounter on RefChosen when the pick named several:
// each live one takes the counters, in pick order.
func (s *State) putCounterChosen(k *prep, in *kop.Instr) {
	n := s.value(k, in.A)
	for i := 0; i < int(s.g.nchosen); i++ {
		o := s.g.chosen[i]
		if o == NoObj || s.objs[o].zone != kop.ZoneBattlefield {
			continue
		}
		sl := s.objs[o].slot
		m := s.placeCounters(k, sl, int(in.C), n, s.perms[sl].ctrl, ctrPutEffect)
		if m > 0 && k.anyCtrAdded {
			s.ctrNote(k, sl, int(in.C))
		}
		if m > 0 && s.evLive(kop.TrigCounterAddedOnce) {
			s.fireObj(k, kop.TrigCounterAddedOnce, sl, s.perms[sl].obj, s.perms[sl].ctrl, int16(m))
		}
	}
}
