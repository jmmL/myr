package oracle

import (
	"cmp"
	"fmt"
	"io"
	"slices"
	"sync"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/engine/state"
)

// The step check (kfuzz -steps). The lockstep sees a fault only when the two
// engines differ. Two kinds of fault can hide from that, and both are looked for
// at every decision of an ordinary game:
//
//   - a position the rules forbid (brokenRule), which both engines may reach;
//   - a copy that is not one. A search copies the kernel's state and plays on. A
//     copy is therefore played on beside the game, with the game's own choices,
//     and must pose the same questions from the same positions; and other copies
//     are played on with random choices, which must not panic, and must leave the
//     game (which gorge still checks) and the first copy as they were.
//
// A fault ends the game as a Divergence with What "steps". The copy beside the
// game is not compared at the game's last step, where nothing is asked.

const (
	stepCopyEvery = 40 // decisions a copy is played on before a new one is taken
	stepForkEvery = 10 // one decision in this many is played on at random
	stepForkLen   = 30 // decisions of a random line
)

// StepStats counts what the check looked at, over all the games of a run.
type StepStats struct {
	mu sync.Mutex
	StepCounts
}

// StepCounts are StepStats' counts.
type StepCounts struct {
	Positions int // positions held against the rules
	Copies    int // copies played on beside a game
	Beside    int // questions such a copy posed, compared with the game's
	Lines     int // random lines played on copies
	BotLines  int // those of them on the bots' settings
	Moves     int // decisions in them
}

func (st *StepStats) add(x StepCounts) {
	st.mu.Lock()
	defer st.mu.Unlock()
	st.Positions += x.Positions
	st.Copies += x.Copies
	st.Beside += x.Beside
	st.Lines += x.Lines
	st.BotLines += x.BotLines
	st.Moves += x.Moves
}

// Print writes the counts.
func (st *StepStats) Print(w io.Writer) {
	st.mu.Lock()
	defer st.mu.Unlock()
	fmt.Fprintf(w, "steps: %d positions held against the rules; %d copies played on beside their games, %d questions compared; %d random lines on copies, %d on the bots' settings, %d decisions\n",
		st.Positions, st.Copies, st.Beside, st.Lines, st.BotLines, st.Moves)
	if st.Positions == 0 || st.Beside == 0 || st.Moves == 0 {
		fmt.Fprintln(w, "steps: NOTHING WAS CHECKED")
	}
}

type stepCheck struct {
	base  Policy
	st    *StepStats
	n     int
	pool  *dirac.ForkPool
	rnd   dirac.RandomPolicy
	copy  *realSide // the copy beside the game, its question posed; nil before the first
	age   int
	last  []Canon         // the game's answers since the copy's question was posed: several where a play's end was proved (handproof.go)
	spoil func(*realSide) // a test plants a fault in the copy with it
	fork  int             // one decision in this many is played on at random; 0: stepForkEvery
}

// StepCheck arms rc and pol for one game with the step check; any Check already
// in rc runs first. Both must be used for that game.
func StepCheck(rc RunConfig, pol Policy, seed uint64, st *StepStats) (RunConfig, Policy) {
	return (&stepCheck{st: st}).arm(rc, pol, seed)
}

func (c *stepCheck) arm(rc RunConfig, pol Policy, seed uint64) (RunConfig, Policy) {
	c.base, c.pool, c.rnd = pol, dirac.NewForkPool(), dirac.NewRandomPolicy(seed^0x517cc1b727220a95)
	check := rc.Check
	rc.Check = func(g *GorgeSide, k Side) *Divergence {
		if check != nil {
			if d := check(g, k); d != nil {
				return d
			}
		}
		r, ok := k.(*realSide)
		if !ok || r.d.Kind == dirac.DkNone {
			return nil
		}
		var did StepCounts
		field, why := c.look(r, &did)
		c.st.add(did)
		if why == "" {
			return nil
		}
		return &Divergence{What: "steps", Field: field, Detail: why}
	}
	return rc, c
}

func (c *stepCheck) forkEvery() int { return cmp.Or(c.fork, stepForkEvery) }

// Pick is the wrapped policy's, remembered for the copy.
func (c *stepCheck) Pick(x *PickCtx) Canon {
	a := c.base.Pick(x)
	c.last = append(c.last, a)
	return a
}

// PolicyFallbacks is the wrapped policy's.
func (c *stepCheck) PolicyFallbacks() int { return PolicyFallbacks(c.base) }

func (c *stepCheck) look(r *realSide, did *StepCounts) (field, why string) {
	c.n++
	var p Projection
	r.Project(&p)
	if r.d.Kind == dirac.DkPriority {
		did.Positions++
		if why := c.brokenRule(&p, r); why != "" {
			return "rule", why
		}
	}
	if c.copy != nil && len(c.last) > 0 {
		did.Beside++
		if why := c.beside(r, &p); why != "" {
			return "copy", fmt.Sprintf("a copy %d decisions old: %s", c.age, why)
		}
	}
	c.last = c.last[:0]
	if c.copy == nil || c.age >= stepCopyEvery {
		did.Copies++
		c.copy, c.age = r.copied(c.pool), 0
		if c.spoil != nil {
			c.spoil(c.copy)
		}
	}
	if c.n%c.forkEvery() == 0 {
		did.Lines++
		if why := c.randomLine(r, did); why != "" {
			return "random line on a copy", why
		}
	}
	return "", ""
}

// copied is a copy of the side at its posed question.
func (r *realSide) copied(pool *dirac.ForkPool) *realSide {
	f := &realSide{kcfg: r.kcfg, tbl: r.tbl, m: r.m, n: r.n, gname: r.gname, tidx: r.tidx, nameless: r.nameless, origin: r.origin, generated: r.generated}
	f.s.CopyFrom(&r.s)
	f.s.UseForkPool(pool)
	f.d, f.opts = r.d, slices.Clone(r.opts)
	return f
}

// beside gives the copy the game's last answers and compares where it gets to.
func (c *stepCheck) beside(r *realSide, p *Projection) (why string) {
	defer func() {
		if x := recover(); x != nil {
			why = fmt.Sprintf("panics on %v: %v", c.last, x)
		}
	}()
	c.age++
	for _, a := range c.last {
		c.copy.Apply(a)
		c.copy.Step()
	}
	a, b := &r.d, &c.copy.d
	if a.Kind != b.Kind || a.Player != b.Player || a.Sub != b.Sub || !slices.Equal(a.Options[:a.N], b.Options[:b.N]) {
		return fmt.Sprintf("the game asks p%d %v, the copy p%d %v", a.Player, actionStrings(r.opts), b.Player, actionStrings(c.copy.opts))
	}
	var q Projection
	c.copy.Project(&q)
	if !p.equal(&q) {
		return fmt.Sprintf("the position differs (ref the game, kernel the copy): %v", DiffProjection(p, &q))
	}
	return ""
}

// randomLine plays a copy on with random choices, half of the lines from a
// priority on the trained bots' settings, as their search does. The rules hold
// there too, and the engine may not stop at a rule it does not model.
func (c *stepCheck) randomLine(r *realSide, did *StepCounts) (why string) {
	f := r.copied(c.pool)
	n := 0
	var last dirac.Action
	defer func() {
		did.Moves += n
		if x := recover(); x != nil {
			why = fmt.Sprintf("panics %d decisions on, after %v: %v", n, last, x)
		}
	}()
	if f.d.Kind == dirac.DkPriority && c.n/c.forkEvery()%2 == 0 {
		did.BotLines++
		f.s.BotMenu()
		f.s.StepInto(&f.d)
	}
	var p Projection
	for n < stepForkLen && f.d.Kind != dirac.DkNone {
		last = c.rnd.Pick(&f.d)
		f.s.Apply(last)
		f.s.StepInto(&f.d)
		n++
		if f.d.Kind == dirac.DkPriority {
			f.Project(&p)
			if why := c.brokenRule(&p, f); why != "" {
				return fmt.Sprintf("%d decisions on, after %v: %s", n, last, why)
			}
		}
	}
	if x := f.s.StallReason(); dirac.StallIsUnmodelled(x) {
		return fmt.Sprintf("stops %d decisions on, after %v: %s", n, last, dirac.StallName(x))
	}
	return ""
}

// enchantsCreatures reports whether object i is an Aura for creatures alone.
func (r *realSide) enchantsCreatures(i int) bool {
	e := &r.tbl.Cards[r.kp.Objs[i].Card].Enchant
	if e.Kind != kop.TgtObject {
		return false
	}
	for f := e.Filter; ; f = r.tbl.Filters[f].Or { // each alternative of "enchant creature, land, or planeswalker"
		if r.tbl.Filters[f].Types != kop.TCreature {
			return false
		}
		if r.tbl.Filters[f].Or == 0 {
			return true
		}
	}
}

// brokenRule names what the rules forbid in a position where a player has
// priority, "" when nothing was found. State-based actions have been made and
// triggers put on the stack by then (CR 117.5). Not looked at: deathtouch
// damage (704.5h), finished Sagas (704.5s), and what an Aura or Equipment may
// be attached to beyond being a creature (protection, "creature you control").
func (c *stepCheck) brokenRule(p *Projection, r *realSide) string {
	if n := r.s.NumPending(); n > 0 {
		return fmt.Sprintf("%d triggers wait at priority (CR 117.5)", n)
	}
	name := func(i int) string { return fmt.Sprintf("#%d %s", i, r.gname[r.kp.Objs[i].Card]) }
	var own [MaxSeats]int
	var libs, hands [MaxSeats]int
	var graves, lib [MaxSeats][MaxInst]bool
	type legend struct {
		name string // the name it has now: a turned-over card's back face, a copy's original
		ctrl uint8
	}
	legends := map[legend]int{}
	for i := 0; i < int(p.NInst); i++ {
		x := &p.Cards[i]
		token, copied := x.Flags&FToken != 0, x.Flags&FCopy != 0
		if x.Zone == ZoneNone || x.Zone == ZoneCeased {
			if !token && !copied {
				return name(i) + ", a card, is in no zone"
			}
			continue
		}
		if int(x.Owner) >= int(r.n) || int(x.Controller) >= int(r.n) {
			return name(i) + " has no such owner or controller"
		}
		if !token && x.Card != NoCardIndex {
			own[x.Owner]++
		}
		switch x.Zone {
		case ZoneLibrary:
			libs[x.Owner]++
			if lib[x.Owner][x.Pos] {
				return name(i) + " shares its place in the library"
			}
			lib[x.Owner][x.Pos] = true
		case ZoneHand:
			hands[x.Owner]++
		case ZoneGraveyard:
			if graves[x.Owner][x.Pos] {
				return name(i) + " shares its place in the graveyard"
			}
			graves[x.Owner][x.Pos] = true
		}
		if token && x.Zone != ZoneBattlefield && x.Zone != ZoneStack {
			return fmt.Sprintf("%s, a token, is in zone %d (CR 704.5d)", name(i), x.Zone)
		}
		for k, n := range x.Counters {
			if n < 0 {
				return fmt.Sprintf("%s has %d counters of kind %d", name(i), n, k)
			}
		}
		if x.Zone != ZoneBattlefield {
			if x.Damage != 0 || x.Flags&(FTapped|FAttacking|FBlocking) != 0 {
				return fmt.Sprintf("%s keeps damage or taps off the battlefield", name(i))
			}
			continue
		}
		if x.Flags&FPhasedOut != 0 {
			continue
		}
		ty := kop.TypeMask(x.Chars.Types)
		switch {
		case x.Damage < 0:
			return name(i) + " has negative damage"
		case ty&kop.TCreature != 0 && x.Toughness <= 0:
			return fmt.Sprintf("%s is a creature with toughness %d (CR 704.5f)", name(i), x.Toughness)
		case ty&kop.TCreature != 0 && x.Damage >= x.Toughness && kop.KwMask(x.Chars.Keywords)&kop.KwIndestructible == 0:
			return fmt.Sprintf("%s has %d damage and toughness %d (CR 704.5g)", name(i), x.Damage, x.Toughness)
		case ty&kop.TPlaneswalker != 0 && x.Counters[CtrLoyalty] == 0:
			return name(i) + " is a planeswalker with no loyalty (CR 704.5i)"
		case x.Counters[CtrP1P1] > 0 && x.Counters[CtrM1M1] > 0:
			return name(i) + " has both +1/+1 and -1/-1 counters (CR 704.5q)"
		case ty&kop.TCreature == 0 && x.Flags&(FAttacking|FBlocking) != 0:
			return name(i) + " is in combat and no creature (CR 506.4)"
		case ty&(kop.TInstant|kop.TSorcery) != 0:
			return name(i) + ", an instant or sorcery, is on the battlefield"
		}
		if ty&kop.TLegendary != 0 {
			k := legend{r.tbl.Cards[r.kp.Objs[i].Card].Name, x.Controller}
			if c, ok := r.s.FeatNameCard(dirac.Obj(i)); ok {
				k.name = r.tbl.Cards[c].Name // renamed (Witness Protection)
			}
			if j, ok := legends[k]; ok && x.Flags&FFaceDown == 0 {
				return fmt.Sprintf("%s and %s are two legends of one player (CR 704.5j)", name(j), name(i))
			}
			legends[k] = i
		}
		if x.AttachedTo == RefNone {
			// (one that enchants a player has its host elsewhere)
			if ty&kop.TAura != 0 && ty&kop.TCreature == 0 && r.tbl.Cards[r.kp.Objs[i].Card].Enchant.Kind != kop.TgtPlayer {
				return name(i) + ", an Aura, is attached to nothing (CR 704.5m)"
			}
		} else if h := int(x.AttachedTo); h < int(p.NInst) {
			host := kop.TypeMask(p.Cards[h].Chars.Types)
			switch {
			case p.Cards[h].Zone != ZoneBattlefield:
				return fmt.Sprintf("%s is attached to %s, which is not on the battlefield", name(i), name(h))
			case ty&kop.TCreature != 0:
				return fmt.Sprintf("%s, a creature, is attached to %s (CR 704.5p)", name(i), name(h))
			case ty&kop.TEquipment != 0 && host&kop.TCreature == 0:
				return fmt.Sprintf("%s equips %s, no creature (CR 704.5n)", name(i), name(h))
			case ty&kop.TAura != 0 && host&kop.TCreature == 0 && r.enchantsCreatures(i):
				return fmt.Sprintf("%s enchants %s, no creature (CR 704.5m)", name(i), name(h))
			}
		}
	}
	for s := 0; s < int(r.n); s++ {
		v := p.seat(s)
		switch {
		case libs[s] != int(*v.lib) || hands[s] != int(*v.hand):
			return fmt.Sprintf("p%d has %d cards in the library and %d in hand, counted as %d and %d", s, libs[s], hands[s], *v.lib, *v.hand)
		case *v.life <= 0 && !r.s.FeatCantLose(uint8(s)):
			return fmt.Sprintf("p%d plays on at %d life (CR 704.5a)", s, *v.life)
		case *v.poison >= 10 && !r.s.FeatCantLose(uint8(s)) || *v.poison < 0:
			return fmt.Sprintf("p%d plays on with %d poison (CR 704.5c)", s, *v.poison)
		case *v.energy < 0:
			return fmt.Sprintf("p%d has %d energy", s, *v.energy)
		}
		for _, n := range v.pool {
			if n < 0 {
				return fmt.Sprintf("p%d's mana pool is %v", s, v.pool)
			}
		}
		if n := len(r.m.Decks[s]) + len(r.m.Sideboards[s]); own[s] != n {
			return fmt.Sprintf("p%d owns %d cards of a deck of %d", s, own[s], n)
		}
	}
	for i := 0; i < int(p.NStack); i++ {
		if e := &p.Stack[i]; e.Kind == 0 && (int(e.Source) >= int(p.NInst) || p.Cards[e.Source].Zone != ZoneStack) {
			return fmt.Sprintf("stack entry %d is a spell that is not on the stack", i)
		}
	}
	for i := 0; i < int(p.NInst); i++ {
		if p.Cards[i].Zone == ZoneStack && !slices.ContainsFunc(p.Stack[:p.NStack], func(e StackProj) bool { return e.Kind == 0 && int(e.Source) == i }) {
			return name(i) + " is on the stack with no entry of its own"
		}
	}
	if (state.Step(p.Step) < state.StepBeginCombat || state.Step(p.Step) > state.StepEndCombat) && slices.ContainsFunc(p.Cards[:p.NInst], func(x CardProj) bool { return x.Flags&(FAttacking|FBlocking) != 0 }) {
		return fmt.Sprintf("a creature is still in combat in step %d (CR 506.4)", p.Step)
	}
	return ""
}
