package dirac

import (
	"math/bits"
	"os"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// "Sacrifice this creature: Add {C}" (Eldrazi Spawn) as a play of its own.
//
// A player with priority may activate a mana ability at any time, for the mana or for the sacrifice alone (CR 605.3a, 117.1d): a
// counter on Writhing Chrysalis, a blocker gone before a lifelinker deals it damage, or mana for a spell while the coloured lands
// stay untapped. The seats of Config.SacMana get it whenever they have priority, whatever it is good for. The mana floats until the
// step ends (CR 106.4), what the sacrifice triggered goes on the stack, and the player keeps priority (CR 117.3c).
//
// "{T}, Sacrifice this artifact: Add one mana of any color" (Treasure) is the same for the seats of Config.SacTreasure. The menu
// lists it once, and the colour is the next question (ctlManaAsk, ChGenManaChoice), as for the sources of mana_priask.go. So is the
// colour of a Spawn that an effect lets tap for any colour (Path of Annihilation), which it does before it goes.
//
// Of permanents that nothing tells apart one is offered (sacPlayAlike). The mana abilities of lands and of creatures that stay are
// still used only in payments.
//
// SacMana's seats are the high bits of genState.solveM, whose low ones are Config.Solver's; SacTreasure's are those of
// genState.priAsk above its lowest.

// DebugSacMana turns it on for every seat of PlayAllConfig and BotMenu. DIRAC_SACMANA=1 sets it.
var DebugSacMana = os.Getenv("DIRAC_SACMANA") == "1"

// DebugSacTreasure is the same for Config.SacTreasure. DIRAC_SACTREASURE=1 sets it.
var DebugSacTreasure = os.Getenv("DIRAC_SACTREASURE") == "1"

// sacPlaysAny: the switch is on for some seat.
func (s *State) sacPlaysAny() bool { return s.g.solveM>>MaxSeats|s.g.priAsk>>1 != 0 }

// sacPlaysOn reports which of these plays seat p gets: a Spawn's (Config.SacMana), a Treasure's (Config.SacTreasure). A trial fork
// (offerTrial) poses none.
func (s *State) sacPlaysOn(p uint8) (spawn, treasure bool) {
	if !s.sacPlaysAny() || !s.offerAll(p) || !s.planFees() || s.offerM&offerTrial != 0 || s.g.availX != 0 {
		return
	}
	return s.g.solveM>>(MaxSeats+p)&1 != 0 && s.k().sacMana, s.g.priAsk>>(1+p)&1 != 0
}

// sacPlayAb is the index of such an ability of the permanent at sl, usable now, -1 for none: no cost but the sacrifice, or that
// and {T}, and a fixed amount of one kind of mana, spent on anything. Only a Treasure's kind may be the player's choice.
func (s *State) sacPlayAb(k *prep, sl Slot, spawn, treasure bool) int {
	pc := s.manaPCAt(k, sl)
	cost := kop.CostSacSelf
	switch {
	case spawn && pc.manaSacOnly && s.canSacOnlyNow(k, sl, pc):
	case treasure && pc.manaSac && s.canTapForManaPC(k, sl, pc):
		cost |= kop.CostTap
	default:
		return -1
	}
	if s.sacBlocked(k, sl) || k.gen != nil && k.gen.anyCantAct && s.actForbidden(k, sl, true) {
		return -1
	}
	abs := k.t.Cards[s.cardAt(sl)].Abilities
	i := int(pc.manaAb)
	if i < 0 || i >= len(abs) {
		return -1
	}
	a := &abs[i]
	if a.Kind != kop.AbMana || a.Cost != (kop.Cost{Flags: cost}) || a.ManaRestrict != 0 || a.ManaRestrictAb != 0 ||
		a.AFlags&(kop.AfLatent|kop.AfManaDynamic|kop.AfManaEachColor|kop.AfManaChosen|kop.AfManaReflect|kop.AfManaChoice|kop.AfManaNonSpell) != 0 || pc.manaN == 0 {
		return -1
	}
	if m := pc.manaCol; m&(m-1) != 0 && (pc.manaSacOnly || m != kop.ColAny || pc.manaN != 1) {
		return -1
	}
	return i
}

// sacPlayAct: a is such a play of the player with priority.
func (s *State) sacPlayAct(k *prep, a Action) bool {
	if !s.sacPlaysAny() || a.Kind() != AkActivate {
		return false
	}
	spawn, treasure := s.sacPlaysOn(s.prio)
	if !spawn && !treasure {
		return false
	}
	ob := &s.objs[Obj(a.Source())]
	return ob.zone == kop.ZoneBattlefield && ob.slot != NoSlot && s.ctrlM[SeatIx(s.prio)].has(ob.slot) && s.sacPlayAb(k, ob.slot, spawn, treasure) == int(a.Mode())
}

// sacPlayOffers adds p's such plays to its menu d.
func (s *State) sacPlayOffers(k *prep, d *Decision, p uint8) {
	spawn, treasure := s.sacPlaysOn(p)
	if !spawn && !treasure {
		return
	}
	var had slotMask
next:
	for m := s.ctrlM[SeatIx(p)]; m.any(); m = m.rest() {
		sl := m.first()
		if s.sacPlayAb(k, sl, spawn, treasure) < 0 {
			continue
		}
		for h := had; h.any(); h = h.rest() {
			if x := h.first(); s.sacPlayAlike(k, x, sl) {
				if s.payWorse(sl, x) { // the newer Treasure goes: the other could attack if it became a creature
					had.clr(x)
					had.set(sl)
				}
				continue next
			}
		}
		had.set(sl)
	}
	for ; had.any(); had = had.rest() {
		sl := had.first()
		d.add(MakeAction(AkActivate, TCode(s.perms[sl].obj), 0, uint8(s.manaPCAt(k, sl).manaAb)))
	}
}

// sacPlayAlike: the permanents at x and y are alike in all that later play could tell apart, tapped ones and new creatures apart from others,
// and neither has an ability on the stack or is what one there is about.
func (s *State) sacPlayAlike(k *prep, x, y Slot) bool {
	ox, oy := s.perms[x].obj, s.perms[y].obj
	for i := range int(s.sp) {
		if e := &s.stack[i]; e.obj == ox || e.obj == oy || e.trigObj == ox || e.trigObj == oy {
			return false
		}
	}
	apart := pfTapped
	if s.isCreature(k, x) {
		apart |= pfSick
	}
	return (s.perms[x].flags^s.perms[y].flags)&apart == 0 && s.payAlike(x, y)
}

// sacPlayDo makes the play, or asks its colour first.
func (s *State) sacPlayDo(k *prep, p uint8, sl Slot) {
	if m := s.sacPlayAskMask(k, p, sl); m&(m-1) != 0 {
		s.g.winSrc, s.g.winUnless, s.g.winUnlessPay, s.g.pickF, s.g.nrem = sl, 0, 0, 0, 0
		s.ctl = ctlManaAsk
		return
	}
	s.sacPlayMake(k, p, sl, 0)
}

// sacPlayAskMask is the kinds of mana that p chooses from as it sacrifices the permanent at sl: what a Spawn can tap for first, or
// what a Treasure makes. One kind or none: nothing to ask.
func (s *State) sacPlayAskMask(k *prep, p uint8, sl Slot) uint8 {
	pc := s.manaPCAt(k, sl)
	if pc.manaSacOnly {
		m, _ := s.sacOwnMaskAsk(k, p, sl)
		return m
	}
	return uint8(pc.manaCol)
}

// sacPlayAskOptions poses the colour.
func (s *State) sacPlayAskOptions(k *prep, d *Decision) {
	d.Kind, d.Sub, d.Player = DkChoose, ChGenManaChoice, s.prio
	for m := s.sacPlayAskMask(k, s.prio, s.g.winSrc); m != 0; m &= m - 1 {
		d.add(MakeAction(AkChoose, 0, 0, uint8(bits.TrailingZeros8(m))))
	}
}

// sacPlayAsked: the ask under way (ctlManaAsk) is for such a play's colour.
func (s *State) sacPlayAsked(k *prep) bool {
	return s.sacPlaysAny() && s.sacPlayAct(k, MakeAction(AkActivate, TCode(s.perms[s.g.winSrc].obj), 0, uint8(s.manaPCAt(k, s.g.winSrc).manaAb)))
}

// sacPlayMake sacrifices the permanent at sl for its mana; p keeps priority. asked is the kind p chose plus one, 0 if there was
// nothing to choose. A Spawn that an effect lets tap for mana (Path of Annihilation) does that first, or that mana is lost.
func (s *State) sacPlayMake(k *prep, p uint8, sl Slot, asked uint8) {
	s.filtMemoReset()
	s.clearPlanSacWitness()
	pc := s.manaPCAt(k, sl)
	col := uint8(kop.C)
	if pc.manaCol != 0 {
		col = uint8(bits.TrailingZeros8(uint8(pc.manaCol)))
	}
	if pc.manaSacOnly {
		s.ctl = ctlPriority // the question is answered: the tap is a play at priority
		s.sacTapFirst(k, p, sl, asked)
	} else if asked != 0 {
		col = asked - 1
	}
	s.emergeFreedDo(k, p, freedStep{sl: sl, gi: -1, sacCol: col})
	s.ctl, s.passes = ctlPriority, 0
}

// sacPlaysApart moves such plays out of menu d, for a check of the quiet proof, which speaks of the others.
func (s *State) sacPlaysApart(k *prep, d Decision) Decision {
	n := 0
	for _, a := range d.Options[:d.N] {
		if !s.sacPlayAct(k, a) {
			d.Options[n] = a
			n++
		}
	}
	d.N = uint16(n)
	return d
}
