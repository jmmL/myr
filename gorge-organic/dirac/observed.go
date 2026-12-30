package dirac

import (
	"fmt"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// InitObservedPriority constructs a simulation root at an empty-stack priority
// window. The caller supplies sampled hidden cards, never an engine's private
// state. History-dependent effects are outside this constructor's surface.
func (s *State) InitObservedPriority(tbl *Table, p *Projection, starter, passes uint8, seed uint64) error {
	if p.NStack != 0 || p.Turn == 0 || p.Active > 1 || p.Prio > 1 || starter > 1 || passes > 1 || p.NObj > MaxObj {
		return fmt.Errorf("unsupported priority snapshot")
	}
	switch p.Step {
	case kop.StepUpkeep, kop.StepDraw, kop.StepMain1, kop.StepBeginCombat, kop.StepMain2, kop.StepEnd:
	default:
		return fmt.Errorf("unsupported priority step %d", p.Step)
	}
	s.initCore(tbl, 2, seed, LockstepConfig(SurfaceAutopay))
	s.ctl, s.turn, s.step, s.active, s.prio, s.passes = ctlPriority, p.Turn, p.Step, p.Active, p.Prio, passes
	s.startPl, s.g.exBase = starter, p.Active
	for seat := uint8(0); seat < 2; seat++ { // seat-ok: a Projection is a two-player observation (Spellbench v2)
		pl := &s.pl[seat]
		pl.cmd, pl.life, pl.landsPlayed, pl.pool = NoObj, p.Life[seat], p.Lands[seat], p.Pool[seat]
	}
	s.nobj = p.NObj
	permanents := 0
	for i := Obj(0); i < p.NObj; i++ {
		o := &p.Objs[i]
		s.objs[i] = object{zone: kop.ZoneNone, slot: NoSlot, chosen: 255}
		if o.Zone == kop.ZoneNone {
			continue
		}
		if int(o.Card) >= len(tbl.Cards) || o.Owner > 1 || o.Ctrl > 1 ||
			o.Flags & ^(ProjTapped|ProjSick) != 0 || o.Flags2 != 0 {
			return fmt.Errorf("unsupported object %d", i)
		}
		s.objs[i].card, s.objs[i].acts = o.Card, o.Owner<<objOwnerShift
		if o.Token {
			s.objs[i].of |= ofToken
		}
		s.mintBirth(i)
		pl := &s.pl[o.Owner]
		switch o.Zone {
		case kop.ZoneLibrary:
			if pl.libLen() >= MaxDeck {
				return fmt.Errorf("library capacity exceeded")
			}
			s.objs[i].zone = kop.ZoneLibrary
			pl.libBottom(i)
		case kop.ZoneHand, kop.ZoneGraveyard, kop.ZoneExile:
			if o.Zone == kop.ZoneHand && pl.handN >= MaxHand ||
				o.Zone == kop.ZoneGraveyard && pl.graveN >= MaxDeck ||
				o.Zone == kop.ZoneExile && pl.exileN >= MaxDeck {
				return fmt.Errorf("zone capacity exceeded")
			}
			s.place(i, o.Zone, false)
		case kop.ZoneBattlefield:
			if permanents >= MaxPerm || tbl.Cards[o.Card].Types&(kop.TInstant|kop.TSorcery) != 0 {
				return fmt.Errorf("invalid permanent %d", i)
			}
			permanents++
			sl := s.enterNF(s.k(), i, o.Ctrl, false, kop.ZoneNone, 0)
			pm := &s.perms[sl]
			pm.flags &^= pfTapped | pfSick
			if o.Flags&ProjTapped != 0 {
				pm.flags |= pfTapped
			}
			if o.Flags&ProjSick != 0 {
				pm.flags |= pfSick
			}
			pm.damage = o.Damage
			for k, n := range o.Counters {
				if !pm.setCtrN(s, k, int(n)) {
					return fmt.Errorf("counter capacity exceeded")
				}
			}
			for k, n := range o.CountersX {
				if !pm.setCtrN(s, int(kop.CtrCharge)+k, int(n)) {
					return fmt.Errorf("counter capacity exceeded")
				}
			}
		default:
			return fmt.Errorf("unsupported zone for object %d", i)
		}
	}
	for i := Obj(0); i < p.NObj; i++ {
		o := &p.Objs[i]
		if o.Zone != kop.ZoneBattlefield || o.Attached == NoObj {
			continue
		}
		if o.Attached >= p.NObj || p.Objs[o.Attached].Zone != kop.ZoneBattlefield {
			return fmt.Errorf("invalid attachment on object %d", i)
		}
		s.attachQuiet(s.k(), s.objs[i].slot, s.objs[o.Attached].slot)
	}
	for seat := uint8(0); seat < 2; seat++ { // seat-ok: a Projection is a two-player observation (Spellbench v2)
		pl := &s.pl[seat]
		if pl.libLen() != int(p.LibN[seat]) || pl.handN != p.HandN[seat] ||
			pl.graveN != p.GraveN[seat] || pl.exileN != p.ExileN[seat] {
			return fmt.Errorf("incomplete zones for p%d", seat)
		}
	}
	s.npend = 0
	if s.over || s.ctl != ctlPriority || s.g.nask != 0 {
		return fmt.Errorf("snapshot did not restore priority")
	}
	return nil
}
