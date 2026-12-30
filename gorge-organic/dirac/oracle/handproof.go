package oracle

import (
	"fmt"
	"io"
	"slices"
	"sort"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/state"
)

// Payments that differ and are both legal (RunConfig.AcceptPayments, off by default).
//
// Which sources pay a cost is the player's choice (CR 601.2g). gorge's planner and the kernel's choose for the player, and not
// always alike, so lockstep reports a difference where neither engine is wrong. With AcceptPayments on, a difference that begins
// with a play is put to a proof: gorge, from its own position before the play, with the sources tapped by hand, must make the same
// play, be asked the same questions with the same choices, give the same answers and reach exactly the kernel's position. Then the
// game goes on from that position on both sides, and the difference is counted (Result.Accepted). So is a play only the kernel's
// menu has, which goes no further than the proof: neither side makes it.
//
// Everything else fails as before: a play that gorge has and the kernel lacks, a play the kernel takes back, a proof that is not
// found, whatever the reason, a difference that begins anywhere but with a play, an engine's error or panic.
//
// AcceptedPayment.Waste marks a payment that is legal but costs more than gorge's own: worth a look, no rules fault.

// AcceptedPayment is one difference that gorge proved legal by hand.
type AcceptedPayment struct {
	Decision int      `json:"decision"` // the canonical decision the play was made or offered at
	Play     string   `json:"play"`     // the card, and how it was played
	Cause    string   `json:"cause"`
	Answers  []string `json:"answers,omitempty"`
	Sources  string   `json:"sources"`         // what the kernel tapped or sacrificed
	Waste    string   `json:"waste,omitempty"` // what the kernel spent beyond gorge's own payment, "" for nothing
}

// The causes of an accepted difference.
const (
	CauseMenu    = "only the kernel's menu has the play"
	CauseInside  = "only the kernel's menu has the play, and gorge can pay it only inside the cast"
	CauseSources = "the kernel pays with other sources"
	CauseMoment  = "the same payment, made at another moment"
	CauseLoses   = "gorge's own payment ends the game"
	CauseUndone  = "gorge's own payment fails and it takes the play back"
)

// menuProofLines is how many ways to complete a play that only the kernel offers are each proved.
const menuProofLines = 4

// handProof is a proof's result. Copies of the line share it.
type handProof struct {
	side     *GorgeSide // the gorge side that reached the line's end
	inside   bool       // no tapping before the play did, only in its payment
	panicked string     // gorge's panic on some way to pay: a fault, whatever the other ways do
}

// openPlay is the play in progress, or the last one until the next priority decision is answered.
type openPlay struct {
	g      *GorgeSide // gorge at the priority decision the play was made at
	r      *realSide  // the kernel there
	start  Projection
	player uint8
	at     int // that decision's number
	a      Canon
	ln     kernelLine
}

// paymentProver is AcceptPayments in one game: nil when it is off, or when the game is not a card set's kernel following gorge.
type paymentProver struct {
	g    *GorgeSide
	r    *realSide
	play *openPlay
	why  string // why the last difference was not accepted
}

func newPaymentProver(rc *RunConfig, lead, follow Side) *paymentProver {
	g, ok := lead.(*GorgeSide)
	r, ok2 := follow.(*realSide)
	if !rc.AcceptPayments || !ok || !ok2 {
		return nil
	}
	return &paymentProver{g: g, r: r}
}

// noProof is what a difference's detail says about its proof.
func (p *paymentProver) noProof(div *Divergence) {
	if p == nil || p.why == "" || div == nil {
		return
	}
	div.Detail = strings.TrimPrefix(div.Detail+"; not proved by hand: "+p.why, "; ")
}

// tried runs line ln of play a against gorge at g, and keeps why it failed.
func (p *paymentProver) tried(g *GorgeSide, a Canon, ln *kernelLine) bool {
	why, div := g.replayByHand(p.r, a, ln)
	if p.g.err == nil && ln.proof.panicked != "" {
		p.why = p.g.playName(a) + ": gorge panics: " + ln.proof.panicked
		return false
	}
	if why == "" && div == nil && ln.proof.side != nil {
		return true
	}
	if div != nil {
		why = strings.TrimSpace(fmt.Sprint(div.Field, " ", div.Detail, " ", strings.Join(div.Diff, "; ")))
	}
	p.why = fmt.Sprintf("%s, answers %v, sources %s: %s", g.playName(a), g.named(ln.answers), g.names(ln.used), why)
	return false
}

// isPlay: a at priority is a cast or an activation, a play with a cost.
func isPlay(a Canon) bool { return a.Kind() != ActPass && a.Kind() != ActPlayLand }

// answered notes answer a to the kernel's decision d, the at-th, before either side takes it.
func (p *paymentProver) answered(d *CDecision, a Canon, at int) {
	if p == nil {
		return
	}
	if d.Kind == DPriority {
		p.play = nil
		if isPlay(a) {
			p.play = &openPlay{g: p.g.probe(), player: d.Player, at: at, a: a}
			p.play.r = p.r.fork(false)
			p.play.r.Step()
			p.r.Project(&p.play.start)
		}
		return
	}
	if p.play != nil {
		p.play.ln.add(p.r, d, a)
	}
}

// add notes answer a to decision d of the kernel side r, before r takes it.
func (ln *kernelLine) add(r *realSide, d *CDecision, a Canon) {
	m := -1
	if i := slices.Index(r.opts, a); a.Kind() == ActMode && i >= 0 {
		m = int(r.d.Options[i].Mode())
	}
	ln.answers, ln.kinds, ln.printed = append(ln.answers, a), append(ln.kinds, d.Kind), append(ln.printed, m)
	ln.opts = append(ln.opts, slices.Clone(d.Options))
}

// useOf notes what player p's permanents and later tokens paid between start and the line's end.
func (ln *kernelLine) useOf(start *Projection, p uint8) {
	for i := 0; i < int(start.NInst); i++ {
		x, y := &start.Cards[i], &ln.end.Cards[i]
		if x.Zone == uint8(state.ZBattlefield) && x.Controller == p && (y.Zone != x.Zone || y.Flags&^x.Flags&FTapped != 0) {
			ln.used = append(ln.used, Ref(i))
		}
	}
	for i := int(start.NInst); i < int(ln.end.NInst); i++ {
		if c := &ln.end.Cards[i]; c.Zone != uint8(state.ZBattlefield) || c.Flags&FTapped != 0 {
			ln.spent = true
		}
	}
}

// menu proves the plays that only the kernel's menu ko has. false: gorge's menu ro has a play the kernel's lacks, or one of them
// could not be proved.
func (p *paymentProver) menu(res *Result, ro, ko []Canon) bool {
	if p == nil || slices.ContainsFunc(ro, func(a Canon) bool { return !slices.Contains(ko, a) }) {
		return false
	}
	var found []AcceptedPayment
	var start Projection
	p.r.Project(&start)
	for _, a := range ko {
		if slices.Contains(ro, a) {
			continue
		}
		if !isPlay(a) {
			return false
		}
		b := &botMenu{strict: true, rng: uint64(res.Decisions)*2654435761 ^ uint64(a)}
		for i := range menuProofLines {
			ln := b.line(p.r, a, nil, true, false)
			if ln == nil {
				p.why = p.g.playName(a) + ": the kernel takes the play back"
				return false
			}
			ln.proof = &handProof{}
			if !p.tried(p.g, a, ln) {
				return false
			}
			cause := CauseMenu
			if ln.proof.inside {
				cause = CauseInside
			}
			if i == 0 || cause == CauseInside && found[len(found)-1].Cause == CauseMenu {
				found = append(found[:len(found)-min(i, 1)], p.accepted(res.Decisions, a, ln, cause))
			}
			if len(ln.answers) == 0 {
				break // there is one way
			}
		}
	}
	res.Accepted = append(res.Accepted, found...)
	return len(found) > 0
}

func (p *paymentProver) accepted(at int, a Canon, ln *kernelLine, cause string) AcceptedPayment {
	return AcceptedPayment{Decision: at, Play: p.g.playName(a), Cause: cause, Answers: p.g.named(ln.answers), Sources: p.g.names(ln.used)}
}

// position proves the kernel's side of a difference that began with the play in progress. The kernel's decision is dk. Where the
// play is not finished yet the kernel finishes it, pol answering. When gorge reaches the same position by hand it goes on from
// there: res has the answers given meanwhile, and both sides are at the next decision. false leaves res as it was.
func (p *paymentProver) position(res *Result, dk CDecision, pol Policy, inSide *Side) bool {
	if p == nil || p.play == nil || p.g.err != nil {
		return false
	}
	pl := p.play
	p.play = nil
	acts, n := len(res.Actions), res.Decisions
	fail := func() bool {
		res.Actions, res.Decisions = res.Actions[:acts], n
		return false
	}
	for range 200 {
		if dk.Kind == DPriority || dk.Kind == DNone {
			break
		}
		a := pol.Pick(&PickCtx{D: &dk, Seq: res.Decisions})
		pl.ln.add(p.r, &dk, a)
		res.Actions = append(res.Actions, a)
		res.Decisions++
		*inSide = p.r
		p.r.Apply(a)
		dk = p.r.Step()
		*inSide = nil
	}
	if over, _ := p.r.Terminal(); dk.Kind != DPriority && !(dk.Kind == DNone && over && p.r.s.StallReason() == dirac.StallNone) {
		return fail()
	}
	p.r.Project(&pl.ln.end)
	pl.ln.useOf(&pl.start, pl.player)
	// A play the kernel took back is a fault, though gorge, its lands tapped by hand, can take it back too.
	if again := (&botMenu{}).line(pl.r, pl.a, pl.ln.answers, false, false); again == nil || !again.end.equal(&pl.ln.end) {
		p.why = p.g.playName(pl.a) + ": the kernel takes the play back"
		return fail()
	}
	pl.ln.proof = &handProof{}
	own, how, fault := pl.own()
	if fault != "" {
		p.why = p.g.playName(pl.a) + ": " + fault
		return fail()
	}
	cause := CauseSources
	switch {
	case pl.ln.proof.side != nil:
		cause = CauseMoment
	case how != "":
		cause = how
	}
	if pl.ln.proof.side == nil && !p.tried(pl.g, pl.a, &pl.ln) {
		return fail()
	}
	ac := p.accepted(pl.at, pl.a, &pl.ln, cause)
	if own != nil {
		ac.Waste = waste(&pl.start, own, &pl.ln.end, pl.player)
	} else if cause == CauseSources {
		ac.Waste = notCompared
	}
	res.Accepted = append(res.Accepted, ac)
	p.g.goOnFrom(pl.ln.proof.side)
	if d := p.g.E.Pending(); d != nil { // the taps by hand are answers the kernel never poses (ordinal.go)
		p.g.Stats.Internal = int(int64(d.Ordinal)-int64(p.r.SeqNo())) + p.g.Stats.Lowered
	}
	return true
}

// notCompared is Waste where gorge's own payment gives no position to compare.
const notCompared = "not compared"

// own makes the play gorge's own way, with its planner's payment, and gives the position at the next priority decision; nil when
// gorge is asked something else, the game ends first or gorge takes the play back. cause names the last two. fault is what no
// other payment excuses: gorge panics, or has a choice the kernel's list lacks. (The clone tapped by hand doesn't show the
// second: a permanent it has already tapped or sacrificed is missing from its own list too.)
func (pl *openPlay) own() (end *Projection, cause, fault string) {
	c := pl.g.probe()
	defer func() {
		if x := recover(); x != nil {
			end, cause, fault = nil, "", fmt.Sprint("gorge panics: ", x)
		}
	}()
	if d := c.Step(); !slices.Contains(d.Options, pl.a) {
		return nil, "", "gorge does not offer it"
	}
	c.Apply(pl.a)
	same := true // the questions and their choices are the kernel's
	for i, x := range pl.ln.answers {
		d := c.Step()
		if d.Kind != pl.ln.kinds[i] {
			if same && unasked(d) {
				return nil, "", fmt.Sprintf("the kernel does not ask gorge's %v %v", d.Kind, c.named(d.Options))
			}
			same = false
			break
		}
		for _, o := range d.Options {
			if !slices.Contains(pl.ln.opts[i], o) && !pl.paidWith(i, o) {
				return nil, "", fmt.Sprintf("the kernel's choices %v lack gorge's %v", c.named(pl.ln.opts[i]), c.named([]Canon{o}))
			}
		}
		if slices.ContainsFunc(pl.ln.opts[i], func(o Canon) bool { return !slices.Contains(d.Options, o) }) {
			same = false
		}
		if !slices.Contains(d.Options, x) {
			break
		}
		c.Apply(x)
	}
	d := c.Step()
	if c.err != nil {
		return nil, "", "gorge: " + c.err.Error()
	}
	if c.E.G.Over {
		return nil, CauseLoses, ""
	}
	if d.Kind != DPriority {
		if same && unasked(d) {
			return nil, "", fmt.Sprintf("the kernel does not ask gorge's %v %v", d.Kind, c.named(d.Options))
		}
		return nil, "", ""
	}
	end = new(Projection)
	c.Project(end)
	pr, pk := *end, pl.ln.end
	if pr.Priority, pk.Priority = 0, 0; same && pr.equal(&pk) {
		pl.ln.proof.side = c
	}
	if i := pl.a.Src(); int(i) < len(end.Cards) && end.Cards[i].Zone == pl.start.Cards[i].Zone && pl.ln.end.Cards[i].Zone != pl.start.Cards[i].Zone &&
		pl.start.Cards[i].Zone != uint8(state.ZBattlefield) {
		return nil, CauseUndone, ""
	}
	return end, "", ""
}

// unasked: d is a choice of the play's own, which the kernel must pose too. Convoke's and improvise's picks can be settled by
// the payment.
func unasked(d CDecision) bool {
	return d.Kind != DPriority && len(d.Options) > 1 && !tapsOnly(d.Options)
}

// paidWith: choice o is of a permanent that the kernel has used up by its i-th question, so the list there lacks it: sacrificed,
// or, where the choice is what to tap, tapped.
func (pl *openPlay) paidWith(i int, o Canon) bool {
	x := o.Src()
	if o.Kind() == ActTarget {
		x = o.Tgt()
	}
	if int(x) >= int(pl.start.NInst) {
		return false
	}
	f := pl.r.fork(false)
	f.Step()
	f.Apply(pl.a)
	f.Step()
	for _, a := range pl.ln.answers[:i] {
		f.Apply(a)
		f.Step()
	}
	var now Projection
	f.Project(&now)
	was, is := &pl.start.Cards[x], &now.Cards[x]
	if was.Zone != uint8(state.ZBattlefield) || is.Zone != was.Zone {
		return is.Zone != was.Zone
	}
	taps := false
	for _, tap := range []string{"convoke", "tapcost"} {
		c, ok := chooseCode(tap)
		taps = taps || ok && o.Kind() == ActChoose+CanonKind(c)
	}
	return taps && is.Flags&^was.Flags&FTapped != 0
}

// goOnFrom puts g at the position of c, a clone that played on from an earlier position of g by hand.
func (g *GorgeSide) goOnFrom(c *GorgeSide) {
	c.E.EndUnpaid()
	c.E.ManaAbilityHook, c.E.StaticTriggerHook, c.E.CoinFlipHook = g.E.ManaAbilityHook, g.E.StaticTriggerHook, g.E.CoinFlipHook
	g.E, g.id = c.E, c.id
	g.fr, g.castCost, g.castX, g.payPips = nil, nil, nil, [6]uint8{}
	g.committed, g.dirty = true, true
}

// waste is what player p spent in the kernel's end ker beyond gorge's own end ref, both from start: permanents gone, life and
// energy, which don't come back, then permanents tapped. Fewer taps don't make up for a permanent gone; of the three that don't
// come back, less of one makes up for more of another.
func waste(start, ref, ker *Projection, p uint8) string {
	if int(p) > 1 {
		return ""
	}
	count := func(e *Projection) (gone, tapped int) {
		for i := 0; i < int(start.NInst); i++ {
			x, y := &start.Cards[i], &e.Cards[i]
			if x.Zone != uint8(state.ZBattlefield) || x.Controller != p {
				continue
			}
			if y.Zone != x.Zone {
				gone++
			} else if y.Flags&^x.Flags&FTapped != 0 {
				tapped++
			}
		}
		return
	}
	g1, t1 := count(ref)
	g2, t2 := count(ker)
	var more []string
	for _, x := range []struct {
		n    int
		what string
	}{{g2 - g1, "permanents gone"}, {int(ref.Life[p] - ker.Life[p]), "life"}, {int(ref.Energy[p] - ker.Energy[p]), "energy"}} {
		if x.n < 0 {
			return ""
		}
		if x.n > 0 {
			more = append(more, fmt.Sprintf("%d %s", x.n, x.what))
		}
	}
	if t2 > t1 {
		more = append(more, fmt.Sprintf("%d permanents tapped", t2-t1))
	}
	return strings.Join(more, ", ")
}

// PrintAccepted lists accepted payments by play and cause, the wasteful ones apart.
func PrintAccepted(w io.Writer, games [][]AcceptedPayment) {
	n, played, wasteful := 0, 0, 0
	by := map[string]int{}
	for _, g := range games {
		if len(g) > 0 {
			played++
		}
		for _, a := range g {
			n++
			k := "accepted payment: " + a.Play + ": " + a.Cause
			if a.Waste != "" {
				wasteful++
				k = "accepted payment, more spent than gorge: " + a.Play + ": " + a.Waste
			}
			by[k]++
		}
	}
	fmt.Fprintf(w, "accepted payments: %d in %d games, %d of them spent more than gorge's own\n", n, played, wasteful)
	var ks []string
	for k := range by {
		ks = append(ks, k)
	}
	sort.Strings(ks)
	for _, k := range ks {
		fmt.Fprintf(w, "%s (%d)\n", k, by[k])
	}
}
