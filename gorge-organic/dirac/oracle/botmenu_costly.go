package oracle

import (
	"fmt"
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// The part of the bot menu check (botmenu.go) that sees a play missing from the bot
// menu when only a costly source can pay for it: a Treasure or an Eldrazi Spawn
// (sacrificed), Phyrexian Tower (takes a creature), a land that costs life, a source
// that sets off a trigger. tappedMenu taps by hand before the play and must leave those
// untapped, because what they cost changes which plays are legal.
//
// Here the play comes first. A clone of gorge proposes each play that the bot menu lacks
// as if mana were no matter, chooses its modes and targets at random with nothing yet
// tapped or sacrificed, and then pays inside it with whichever sources it can (CR
// 601.2b-h, 602.2b). When the play ends up on the stack it was legal from the position
// the bot menu was made in, whatever the payment cost: no sacrifice, death or trigger
// of the payment can have made it so.

const botMenuCostlyTries = 4 // random ways to answer and pay for one play

// roll is intn on a stream of its own, so that the other comparisons' random answers,
// and with them older recordings, stay as they were.
func (b *botMenu) roll(n int) int {
	b.rng2 = b.rng2*6364136223846793005 + 1442695040888963407
	return int((b.rng2 >> 33) % uint64(n))
}

// costlyMenu checks that no play gorge can make and pay for is missing from menu.
func (b *botMenu) costlyMenu(g *GorgeSide, r *realSide, menu []Canon) *Divergence {
	var with []string // the sources there are
	for id := range g.manaSources() {
		with = append(with, g.E.G.Obj(id).Face().Name)
	}
	if len(with) == 0 {
		return nil
	}
	slices.Sort(with)
	p := g.E.Pending().Player
	ready := 0 // what else could be tapped or sacrificed: a play is tried again when there is more of it
	for i := range g.E.G.Objs {
		if o := &g.E.G.Objs[i]; o.Zone == state.ZBattlefield && o.Controller == p && !o.Tapped {
			ready++
		}
	}
	u := g.probe()
	if !u.E.PoseUnpaid() {
		return nil
	}
	u.unpaid = true
	b.st.note(func() { b.st.Costly++ })
	for _, a := range u.Step().Options {
		if a.Src() == RefNone || a.Kind() == ActPlayLand || slices.Contains(menu, a) {
			continue
		}
		if r.s.HeldOut(dirac.Obj(a.Src())) {
			b.st.skip("every source: a play just undone twice")
			continue
		}
		key := fmt.Sprint(p, g.playName(a), with)
		if b.paid == nil {
			b.paid = map[string]int{}
		}
		if last, ok := b.paid[key]; ok && last >= ready {
			continue
		}
		b.paid[key] = ready
		b.st.note(func() { b.st.CostlyTried++ })
		idles, never := false, true
		for try, left := 0, botMenuCostlyTries; left > 0 && try < 3*botMenuCostlyTries; try++ {
			how, idle := b.payAny(g, u, a, try%2 == 0)
			if idles = idles || idle; !idle {
				left-- // another creature sacrificed may leave the play something to do
			}
			never = never && how == ""
			if how != "" && !idle {
				return botDiv("missing from the bot menu", fmt.Sprintf("%s can be paid inside the play: %s", g.playName(a), how), u.fr.cur.Options, menu)
			}
		}
		if never {
			b.st.note(func() { b.st.CostlyShort++ })
		}
		if idles {
			b.st.skip("every source: a play that does nothing, its payment having sacrificed its targets or its own permanent")
		}
	}
	return nil
}

// payAny makes gorge's play a before it is paid (u is g with such plays posed), with
// random answers. most taps the plain sources first and each for all it can make, in the
// colours owed, which pays most costs there is mana for; otherwise source, ability and
// colour are random. how is the answers and sources if the play reaches the stack, "" if
// it is taken back; idle says that the play does nothing because of what the payment
// sacrificed: all its targets (CR 608.2b), the one that was to deal the damage (Stump
// Stomp), or the permanent whose ability it is and which alone it changes (adapt). Legal, but no play a bot misses.
func (b *botMenu) payAny(g, u *GorgeSide, a Canon, most bool) (how string, idle bool) {
	defer func() {
		if recover() != nil {
			how, idle = "", false
			b.st.skip("every source: gorge fails on a play made before it is paid")
		}
	}()
	c := u.probe()
	c.unpaid = true
	var used []state.ObjID
	c.manual = func(d *decision.Decision) []int {
		var os, plain []int
		for _, o := range d.Options {
			if o.Kind == "activate" {
				if os = append(os, o.Index); o.Cost == "" {
					plain = append(plain, o.Index)
				}
			}
		}
		if len(os) > 0 {
			if most && len(plain) > 0 {
				os = plain // a creature taps before Phyrexian Tower takes it
			}
			o := optByIndex(d, os[b.roll(len(os))])
			used = append(used, o.Obj)
			return []int{o.Index}
		}
		// Which ability of the source, and its colour. nil: what is still owed.
		switch {
		case d.Min > 1:
			return nil
		case !most:
			return []int{d.Options[b.roll(len(d.Options))].Index}
		}
		best, n, same := 0, -1, true
		for i, o := range d.Options {
			m := manaMade(o.Label)
			same = same && (i == 0 || m == n)
			if m > n {
				best, n = o.Index, m
			}
		}
		if same {
			return nil
		}
		return []int{best}
	}
	var pr Projection
	var top StackProj // the play, once it is made
	made := func() (n int) {
		c.Project(&pr)
		for i := range int(pr.NStack) {
			if pr.Stack[i].Kind != 2 && pr.Stack[i].Source == a.Src() {
				n, top = n+1, pr.Stack[i]
			}
		}
		return n
	}
	n := made()
	before := pr
	player := g.E.Pending().Player
	energy := g.E.G.Players[player].Counter("ENERGY")
	if !slices.Contains(c.Step().Options, a) {
		return "", false
	}
	c.Apply(a)
	c.atEnd = true
	var answers []Canon
	for range 80 {
		d := c.Step()
		if c.err != nil {
			b.st.skip("every source: gorge fails on a play made before it is paid")
			return "", false
		}
		if d.Kind == DNone {
			return "", false // the payment ended the game
		}
		if d.Kind == DPriority {
			if made() <= n && (a.Kind() == ActActivate || pr.Cards[a.Src()].Zone == before.Cards[a.Src()].Zone) {
				return "", false // neither on the stack nor, as suspend and plot do it, moved
			}
			es := c.E.L.Events[len(g.E.L.Events):]
			if paidTwice(es) || !paidInFull(es, player, energy, answers) {
				return "", false
			}
			var gone []state.ObjID
			for i := range int(before.NInst) {
				if before.Cards[i].Zone == uint8(state.ZBattlefield) && pr.Cards[i].Zone != before.Cards[i].Zone {
					id, _ := g.object(Ref(i))
					gone = append(gone, id)
				}
			}
			left := func(x Ref) bool {
				return x < RefPlayer && int(x) < int(before.NInst) && before.Cards[x].Zone == uint8(state.ZBattlefield) && pr.Cards[x].Zone != before.Cards[x].Zone
			}
			ts := top.Targets[:min(int(top.NTargets), len(top.Targets))]
			alive := slices.ContainsFunc(ts, func(x Ref) bool { return !left(x) })
			switch {
			case len(ts) > 0 && !alive:
				idle = true
			case slices.ContainsFunc(ts, left), a.Kind() == ActActivate && left(a.Src()):
				idle = c.resolvesToNothing(a.Src())
			}
			return fmt.Sprintf("answers %v, sources %s, sacrificed %s", c.named(answers), g.sources(used), g.sources(gone)), idle
		}
		i, lo := b.roll(len(d.Options)), 0
		if code, _ := chooseCode("multikick"); a.Mode() != 0 && d.Options[0] == Pack(ActChoose+CanonKind(code), RefNone, RefNone, 0) {
			lo = 1 // replicated or kicked no times it is the plain cast, on the menu as itself
		}
		if len(d.Options) > 8 && d.Options[0].Src() == RefNone && d.Options[0].Tgt() == RefNone && b.roll(4) != 0 {
			i = b.roll(4) // a number, X or how often to kick: mostly a small one, which can be paid
		}
		x := d.Options[min(max(i, lo), len(d.Options)-1)]
		answers = append(answers, x)
		c.Apply(x)
	}
	return "", false
}

// paidTwice reports whether a permanent left the battlefield twice in es without coming
// back between: gorge lets Phyrexian Tower take what the play's own cost already chose to
// sacrifice, which pays both with one permanent (not allowed, CR 601.2h).
func paidTwice(es []events.Event) bool {
	gone := map[state.ObjID]bool{}
	for _, ev := range es {
		if ev.Kind != events.MoveZone {
			continue
		}
		if ev.From == state.ZBattlefield && gone[ev.Obj] {
			return true
		}
		gone[ev.Obj] = ev.From == state.ZBattlefield
	}
	return false
}

// paidInFull reports whether player p, who had that much energy before es, had enough for
// all es took, and lost life if an answer paid life. Proposed before it is paid, gorge
// lets one energy pay a mana ability and the play's own cost (Solar Transformer's {R} for
// a Reiterating Bolt replicated with the last {E}{E}{E}), and lets a player pay life whose
// life total can't change (Flare of Fortitude, then Dismember; CR 119.8).
func paidInFull(es []events.Event, p state.PlayerID, energy int32, answers []Canon) bool {
	lost := false
	for _, ev := range es {
		switch {
		case ev.Player != p:
		case ev.Kind == events.PlayerCounterChange && ev.Counter == "ENERGY":
			if energy += ev.Amount; energy < 0 {
				return false
			}
		case ev.Kind == events.LifeChange && ev.Amount < 0:
			lost = true
		}
	}
	pay, _ := chooseCode("pay")
	return lost || !slices.Contains(answers, Pack(ActChoose+CanonKind(pay), RefNone, RefNone, 7))
}

// resolvesToNothing plays c on, both players passing, until the spell or ability of src on
// the stack has resolved, and reports whether that changed nothing but where a spell's card is.
func (c *GorgeSide) resolvesToNothing(src Ref) bool {
	c = c.probe()
	at := func(p *Projection) int { // its place on the stack
		for i := range int(p.NStack) {
			if p.Stack[i].Kind != 2 && p.Stack[i].Source == src {
				return i
			}
		}
		return -1
	}
	var pr, last Projection
	spell := false
	for range 40 {
		d := c.Step()
		c.Project(&pr)
		i := at(&pr)
		if i < 0 {
			if spell {
				last.Cards[src] = pr.Cards[src]
			}
			for _, p := range []*Projection{&pr, &last} {
				p.NStack, p.Stack, p.Priority = 0, [MaxStack]StackProj{}, 0
			}
			return pr.equal(&last)
		}
		last, spell = pr, pr.Stack[i].Kind == 0
		if d.Kind != DPriority {
			if i == int(pr.NStack)-1 || d.Kind == DNone {
				return false // it asks something as it resolves
			}
			c.Apply(d.Options[0]) // a trigger above it
			continue
		}
		c.Apply(Pack(ActPass, RefNone, RefNone, 0))
	}
	return false
}

// sources names what was used, in order.
func (g *GorgeSide) sources(ids []state.ObjID) string {
	var out []string
	for _, id := range ids {
		out = append(out, fmt.Sprintf("%s#%d", g.E.G.Obj(id).Face().Name, g.InstRef(id)))
	}
	return "[" + strings.Join(out, ", ") + "]"
}

// manaMade is how many mana an option of a source's ability makes, by its label ("Sacrifice a creature: Add BB").
func manaMade(label string) int {
	_, m, _ := strings.Cut(label, "Add ")
	m, _, _ = strings.Cut(m, " ")
	return len(m)
}
