package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Triggers of a payment. A spell is on the stack before its mana abilities are
// activated (CR 601.2a, 601.2g), so whatever they trigger waits until a player
// would next get priority, after the spell is cast (CR 601.2i, 603.3), and goes on
// the stack above it, where the opponent can answer it: Nadier's Nightblade when an
// Eldrazi Spawn is sacrificed for mana, Thought-Knot Seer under Phyrexian Tower.
// An activation follows the same steps (CR 602.2b), and a special action's
// triggers wait for the next priority too (CR 116.3).
//
// gorge pays many plays by activating the sources at priority first, and its
// triggers then go below the play, or resolve before a sorcery-speed one. The
// comparison settings keep that; a seat offered every play (Config.OfferAll) has
// the rule's order.

// DebugPayTriggersEarly is the mutation switch: gorge's order in every setting.
var DebugPayTriggersEarly bool

// payTriggersWait: what seat p's mana abilities trigger waits until its play is made.
func (s *State) payTriggersWait(p uint8) bool { return s.offerAll(p) && !DebugPayTriggersEarly }

// payHeld: s is making a play whose payment triggers wait, so no prefix may put
// them on the stack. A fork is another State: a search it runs is not held.
func (s *State) payHeld() bool { return s.pool != nil && s.pool.payHold == s }

// heldSkips: s is held, so its prefix leaves out step a of its path, an answer or
// a pass for a trigger the search had on the stack.
func (s *State) heldSkips(a Action) bool {
	if !s.payHeld() {
		return false
	}
	s.pool.payPassed = s.pool.payPassed || a.Kind() == AkPass
	return true
}

// heldActivates notes an activation of a prefix's path. One after a pass may need
// what the trigger did (a source it untapped, a token it made).
func (s *State) heldActivates() {
	if s.payHeld() && s.pool.payPassed {
		s.pool.payRests = true
	}
}

// applyPriority applies the priority holder's action a.
func (s *State) applyPriority(k *prep, a Action) {
	if a.Kind() == AkPass || a.Kind() == AkPlayLand || !s.payTriggersWait(s.prio) {
		s.applyPriorityPlay(k, a)
		return
	}
	if s.pool == nil {
		s.pool = new(ForkPool)
	}
	f := s.pool // it may hold an outer State's play, when a search applies one on a fork
	hold, passed, rests := f.payHold, f.payPassed, f.payRests
	f.payHold = s
	s.applyPriorityPlay(k, a)
	f.payHold, f.payPassed, f.payRests = hold, passed, rests
}

// runPrefixesHeld is runPrefixes under payHeld. The search that found the prefix
// let its triggers resolve, and the play may need what they made (a Treasure). So
// when the play is not payable with them still waiting, the prefix is made again
// as the search made it: mana abilities before the play, the triggers resolved
// with both players passing (CR 605.3a, 117.4). So is a play that can target
// something only since the prefix.
//
//go:noinline
func (s *State) runPrefixesHeld(k *prep, a Action, p uint8, grants, grantFirst bool) (ran, tapX bool) {
	n0, saved := s.npend, s.fork()
	defer s.unfork()
	s.pool.payPassed, s.pool.payRests = false, false
	ran, tapX = s.runPrefixes(k, a, p, grants, grantFirst)
	if !s.pool.payRests && (s.npend == n0 || s.heldPlayPays(k, a, p) && !s.heldLosesX(k, a, saved) && !s.heldTargetsPaid(k, a, p, saved)) {
		return ran, tapX
	}
	s.CopyFrom(saved)
	s.pool.payHold = nil
	ran, tapX = s.runPrefixes(k, a, p, grants, grantFirst)
	if s.npend != 0 || s.sp > saved.sp {
		s.resolvePrefixPlay(k, a, p, saved.sp, s.playNeedsEmptyStack(k, a))
	}
	s.pool.payHold = s
	return ran, tapX
}

// DebugKeepSpareSacs is the mutation switch: a held prefix sacrifices all the search did.
var DebugKeepSpareSacs bool

// dropSpareSacs takes out of the held prefix g each source's own sacrifice the play
// is payable without. The search can't make a sorcery-speed play over the trigger of
// a first sacrifice, so it sacrifices on before it lets the trigger resolve: both
// Eldrazi Spawns for Eladamri, Korvecdal's {1}{G}{G} under Path of Annihilation, where
// two taps and one sacrifice pay it. Only a plain hand cast or an activation: another way to cast can
// ask for a sacrifice of its own afterwards (emerge).
func (s *State) dropSpareSacs(k *prep, a Action, p uint8, g *grantSrch) {
	if !s.payHeld() || DebugKeepSpareSacs || !(a.Kind() == AkCast && a.Mode() == 0 || a.Kind() == AkActivate) {
		return
	}
	f := s.pool
	for i := g.np - 1; i > 0; i-- {
		if g.path[i].kind != stepAct || !g.path[i].sac {
			continue
		}
		st := g.path[i]
		copy(g.path[i:g.np-1], g.path[i+1:g.np])
		g.np--
		t := s.fork()
		passed, rests := f.payPassed, f.payRests
		f.payHold, f.payPassed, f.payRests = t, false, false
		t.grantApply(k, g)
		pays := !f.payRests && t.heldPlayPays(k, a, p)
		f.payHold, f.payPassed, f.payRests = s, passed, rests
		s.unfork()
		if !pays {
			copy(g.path[i+1:g.np+1], g.path[i:g.np])
			g.path[i] = st
			g.np++
		}
	}
}

// heldTargetsPaid: play a can target what it couldn't before its prefix, in the
// State saved. Targets are chosen before the mana abilities of the payment are
// activated (CR 601.2c, 601.2g), so a card it sacrifices is a target only when it
// was sacrificed before the play, and then the triggers don't wait for it: Pyretic
// Rebirth returning the Reef Worm Phyrexian Tower took, an Aura on the Indebted
// Spirit that stopped being one as its host died. It is asked before the targets
// and modes are chosen, so a play that then chooses other ones is made that way
// too, a legal order as well (CR 605.3a).
func (s *State) heldTargetsPaid(k *prep, a Action, p uint8, saved *State) bool {
	fresh := func(t *kop.TargetSpec) bool {
		for o := Obj(0); int(o) < int(saved.nobj); o++ {
			if s.targetOK(k, t, p, NoSlot, NoObj, TCode(o)) && !saved.targetOK(k, t, p, NoSlot, NoObj, TCode(o)) {
				return true
			}
		}
		return false
	}
	cast := a.Kind() == AkCast
	if !cast && a.Kind() != AkActivate && a.Kind() != AkBestow {
		return false
	}
	id := s.objs[Obj(a.Source())].card
	if a.Kind() == AkBestow {
		return fresh(&k.t.Cards[id].BestowTgt)
	}
	if cast {
		id = s.castFaceCard(k, a)
		if spellAb(k, id) == 255 { // an Aura's enchant target
			for j := 0; j < kop.MaxTargets; j++ {
				if t := tspec(k, id, 255, j); t != nil && t.Kind != kop.TgtNone && fresh(t) {
					return true
				}
			}
			return false
		}
	}
	c := &k.t.Cards[id]
	for i := range c.Abilities {
		ab := &c.Abilities[i]
		if cast && ab.Kind != kop.AbSpell || !cast && (ab.Kind != kop.AbActivated || i != int(a.Mode())) {
			continue
		}
		for j := range ab.Targets[:ab.NTargets] {
			if fresh(&ab.Targets[j]) {
				return true
			}
		}
	}
	return false
}

// heldLosesX: a's question for X lists a smaller greatest X than with the triggers
// resolved first, from the State saved before the prefix: the Treasure they make
// pays for one more.
func (s *State) heldLosesX(k *prep, a Action, saved *State) bool {
	t := s.fork()
	t.npend = 0
	x := t.greatestX(k, a)
	s.unfork()
	if x < 0 {
		return false
	}
	t = saved.fork()
	early := t.greatestX(k, a)
	saved.unfork()
	return early > x
}

// greatestX makes play a on the fork t, its prefix's triggers resolved first, and
// reads the greatest X its question offers, -1 when no question for X comes. A
// question before it takes its first answer.
func (t *State) greatestX(k *prep, a Action) int {
	t.applyPriorityPlay(k, a) // t is not held (payHeld)
	var d Decision
	for i := 0; i < 8; i++ {
		t.stepRaw(&d, false, true)
		if d.N == 0 || d.Kind == DkPriority || d.Kind == DkNone {
			return -1
		}
		if d.Sub == ChX {
			x := 0
			for _, o := range d.Options[:d.N] {
				x = max(x, int(o.Mode()))
			}
			return x
		}
		t.Apply(d.Options[0])
	}
	return -1
}

// heldPlayPays: a is still offered to p with the payment's triggers waiting.
func (s *State) heldPlayPays(k *prep, a Action, p uint8) bool {
	if s.over || s.ctl != ctlPriority {
		return false
	}
	t := s.fork()
	defer s.unfork()
	t.npend = 0 // the waiting triggers are no part of the menu
	var d Decision
	t.restrOptions(k, &d, p)
	return hasOption(&d, a)
}
