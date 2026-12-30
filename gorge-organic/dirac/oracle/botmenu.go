package oracle

import (
	"fmt"
	"io"
	"maps"
	"slices"
	"sort"
	"strings"
	"sync"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/rules/pay"
	"github.com/adams-shaun/gorge/engine/state"
)

// The bot menu check (kfuzz -surface bot). The trained bots play on settings the
// lockstep never sets (dirac.State.BotMenu): Config.OfferAll adds plays that
// gorge's payment planner never prices, and Config.KeepHand taps other sources
// than gorge's planner does. So the two menus and the two payments are not equal
// by design, and the lockstep's own comparison cannot judge them. The rules can:
// a play is legal when tapping its sources by hand and then making it is legal.
//
// The game itself is the ordinary lockstep on the full surface. At each
// priority decision both sides agree on:
//
//   - each play that only the bot menu has, and each shared play that the bot
//     settings pay in another way, is made on a fork of the kernel. A clone of
//     gorge then taps by hand the sources the kernel used, makes the same play
//     with the same answers, and must reach the same position. When that fails, the
//     clone makes the play first and pays inside it (payInside);
//   - on another clone of gorge the sources that cost no more than their tap are
//     tapped by hand, each for a random colour. Each play gorge then offers must be on the bot menu.
//
// Every question, of the game, the bot menu and the plays made on forks, is also
// asked a second time on a copy and must be the same (askAgain).
//
// A disagreement ends the game as a Divergence with What "botmenu".

const (
	botMenuPerPlay  = 3   // comparisons of one card's one play in a game
	botMenuTries    = 12  // looks at one card's one play in a game (most are paid as in the lockstep)
	botMenuPerGame  = 150 // comparisons in a game
	botMenuClones   = 160 // gorge clones for one comparison
	botMenuCrowd    = 12  // sources of one payment past which a hand search that runs out of clones is cut short and proves nothing
	botMenuTapsOneN = 8   // the hand-tapped menu is sampled at one decision in this many
)

// BotMenuStats counts what the check compared, over all the games of a run.
type BotMenuStats struct {
	mu      sync.Mutex
	Added   int            // plays only the bot menu has, compared
	Repaid  int            // shared plays the bot settings pay in another way, compared
	Menus   int            // hand-tapped menus compared
	Same    int            // plays paid as in the lockstep, not taken to gorge
	Capped  int            // offers of a play already looked at often enough in the game
	Skipped map[string]int // comparisons given up, by cause
	keys    map[string]int // compared plays by card and kind
	// positions looked at for a play missing from the menu that some source pays for, whatever it costs, and the plays tried there (botmenu_costly.go)
	Costly, CostlyTried, CostlyShort int // CostlyShort: no try paid for it, as for most plays there is no mana for
	Followed, Halted, Cut            int // ways to answer a play followed for one that takes it back, those that end in a stop, and plays with more ways than were followed (boardfuzz.go)
}

func (st *BotMenuStats) note(f func()) {
	st.mu.Lock()
	defer st.mu.Unlock()
	if st.Skipped == nil {
		st.Skipped, st.keys = map[string]int{}, map[string]int{}
	}
	f()
}

func (st *BotMenuStats) skip(why string) { st.note(func() { st.Skipped[why]++ }) }

// botMenuCrowded names the comparisons given up because the hand search ran out; finalgames.py's report counts them.
const botMenuCrowded = "too many sources to try by hand"

// Print writes the counts.
func (st *BotMenuStats) Print(w io.Writer) {
	st.note(func() {})
	st.mu.Lock()
	defer st.mu.Unlock()
	fmt.Fprintf(w, "bot menu: %d added plays, %d other payments and %d hand-tapped menus compared with gorge, over %d different plays\n", st.Added, st.Repaid, st.Menus, len(st.keys))
	fmt.Fprintf(w, "bot menu: %d plays paid as in the lockstep, %d offers left out because the game had shown the play often enough\n", st.Same, st.Capped)
	fmt.Fprintf(w, "bot menu: %d plays the menu lacks tried with every source, at %d positions; no payment found for %d\n", st.CostlyTried, st.Costly, st.CostlyShort)
	if st.Followed > 0 {
		fmt.Fprintf(w, "bot menu: %d ways to answer a play followed for one that takes it back, %d ended in a stop; %d plays have more ways\n", st.Followed, st.Halted, st.Cut)
	}
	if st.Added+st.Repaid == 0 {
		fmt.Fprintln(w, "bot menu: NO PLAY WAS COMPARED")
	}
	var ks []string
	for k := range st.Skipped {
		ks = append(ks, k)
	}
	sort.Strings(ks)
	for _, k := range ks {
		fmt.Fprintf(w, "bot menu not compared: %d %s\n", st.Skipped[k], k)
	}
}

// botMenu is the check's state in one game.
type botMenu struct {
	st    *BotMenuStats
	rng   uint64
	rng2  uint64         // costlyMenu's (roll)
	paid  map[string]int // and its looks at a play with the same sources
	n     int
	total int
	seen  map[string]int
	// looked counts the plays completed on dirac, seen the ones taken to gorge
	looked map[string]int
	// tests plant faults with these: in a completed line, and in a second asking
	spoil func(*kernelLine)
	ask   func(*realSide) string
	// strict: a play reversed on any try is no line (handproof.go)
	strict bool
	// dense: a small random board (boardfuzz.go). The hand-tapped menu is compared at every decision, and every play of
	// the menu is followed through its answers for one that takes it back.
	dense bool
}

// askAgain is the side's askAgain, or a test's.
func (b *botMenu) askAgain(r *realSide) string {
	if b.ask != nil {
		return b.ask(r)
	}
	return r.askAgain()
}

func (b *botMenu) intn(n int) int {
	b.rng = b.rng*6364136223846793005 + 1442695040888963407
	return int((b.rng >> 33) % uint64(n))
}

// BotMenuCheck arms rc for one game with the bot menu check; any Check already
// in rc runs first. Its random answers depend on seed alone.
func BotMenuCheck(rc RunConfig, seed uint64, st *BotMenuStats) RunConfig {
	return newBotMenu(seed, st).arm(rc)
}

func newBotMenu(seed uint64, st *BotMenuStats) *botMenu {
	return &botMenu{st: st, rng: seed ^ 0x9e3779b97f4a7c15, rng2: seed ^ 0xd1b54a32d192ed03, paid: map[string]int{}, seen: map[string]int{}, looked: map[string]int{}}
}

func (b *botMenu) arm(rc RunConfig) RunConfig {
	check := rc.Check
	rc.Check = func(g *GorgeSide, k Side) *Divergence {
		if check != nil {
			if d := check(g, k); d != nil {
				return d
			}
		}
		r, ok := k.(*realSide)
		if !ok || g.fr == nil {
			return nil
		}
		if r.d.N > 0 {
			if why := b.askAgain(r); why != "" {
				return botDiv("asked again", why, g.fr.cur.Options, r.opts)
			}
		}
		if g.fr.dk == DPriority {
			return b.decision(g, r)
		}
		return nil
	}
	return rc
}

// fork is a copy of the side's position on the bot settings, or on the
// lockstep's own.
func (r *realSide) fork(bot bool) *realSide {
	f := &realSide{kcfg: r.kcfg, tbl: r.tbl, m: r.m, n: r.n, gname: r.gname, tidx: r.tidx, nameless: r.nameless, origin: r.origin, generated: r.generated, plant: r.plant, cast: r.cast, extra: r.extra}
	f.s.CopyFrom(&r.s)
	if bot {
		f.s.BotMenu()
	} else {
		f.s.PlainMenu()
	}
	return f
}

// probe is a clone of the side at the same decision that poses every decision.
func (g *GorgeSide) probe() *GorgeSide {
	c := &GorgeSide{E: g.E.Clone(), M: g.M, Cfg: g.Cfg, hyp: g.hyp, handSac: g.handSac, sacsFirst: g.sacsFirst}
	c.Cfg.PassElision = false
	c.id = identity{inst: slices.Clone(g.id.inst), obj: slices.Clone(g.id.obj), scanned: g.id.scanned, lay: g.id.lay, ncard: g.id.ncard, gen: g.id.gen}
	return c
}

func (b *botMenu) decision(g *GorgeSide, r *realSide) *Divergence {
	b.n++
	plain := g.fr.cur.Options
	fk := r.fork(true)
	d := fk.Step()
	if d.Kind != DPriority {
		return botDiv("no menu", fmt.Sprintf("the bot settings pose %v", d.Kind), plain, d.Options)
	}
	if why := b.askAgain(fk); why != "" {
		return botDiv("asked again", "the bot menu: "+why, plain, d.Options)
	}
	for _, a := range d.Options {
		if a.Kind() == ActPass || a.Kind() == ActPlayLand {
			continue
		}
		key := g.playName(a)
		if b.total >= botMenuPerGame || b.seen[key] >= botMenuPerPlay || b.looked[key] >= botMenuTries {
			b.st.note(func() { b.st.Capped++ }) // looked at often enough in this game
			continue
		}
		b.looked[key]++
		if b.dense {
			if div := b.takenBack(g, r, a, key); div != nil {
				div.RefOptions, div.KerOptions = actionStrings(plain), actionStrings(d.Options)
				return div
			}
		}
		added := !slices.Contains(plain, a)
		line := b.kernelLine(r, a, nil, true)
		if line != nil && line.again != "" {
			return botDiv("asked again", fmt.Sprintf("%s, after %v: %s", key, g.named(line.answers), line.again), plain, d.Options)
		}
		if line == nil {
			b.seen[key]++
			b.st.skip("no random answers completed the play on dirac: " + key)
			continue
		}
		if !added {
			if p := b.kernelLine(r, a, line.answers, false); p != nil && p.end.equal(&line.end) {
				b.st.note(func() { b.st.Same++ })
				continue // paid as in the lockstep, which compares it when it is played
			}
		}
		b.seen[key]++
		b.total++
		if b.spoil != nil {
			b.spoil(line)
		}
		why, div := g.replayByHand(r, a, line)
		if why != "" {
			b.st.skip(why)
			continue
		}
		b.st.note(func() {
			b.st.keys[key]++
			if added {
				b.st.Added++
			} else {
				b.st.Repaid++
			}
		})
		if div != nil {
			div.Detail = fmt.Sprintf("%s (added: %v), pool %v, answers %v, sources %s: %s", key, added, g.E.G.Players[g.E.Pending().Player].Pool, g.named(line.answers), g.names(line.used), div.Detail)
			div.RefOptions, div.KerOptions = actionStrings(plain), actionStrings(d.Options)
			return div
		}
	}
	if b.n%botMenuTapsOneN == 0 || b.dense {
		if dv := b.tappedMenu(g, r, d.Options); dv != nil {
			return dv
		}
	}
	return b.costlyMenu(g, r, d.Options)
}

func botDiv(field, detail string, ref, ker []Canon) *Divergence {
	return &Divergence{What: "botmenu", Field: field, Detail: detail, RefOptions: actionStrings(ref), KerOptions: actionStrings(ker)}
}

func (g *GorgeSide) object(r Ref) (state.ObjID, bool) {
	if int(r) >= len(g.id.obj) || g.id.obj[r] == 0 {
		return 0, false
	}
	return g.id.obj[r], true
}

// playName is the card, kind and mode of a play.
func (g *GorgeSide) playName(a Canon) string {
	n := "?"
	if id, ok := g.object(a.Src()); ok {
		n = g.E.G.Obj(id).Face().Name
	}
	return fmt.Sprintf("%s|%d|%d", n, a.Kind(), a.Mode())
}

func (g *GorgeSide) names(refs []Ref) string {
	var out []string
	for _, r := range refs {
		if id, ok := g.object(r); ok {
			out = append(out, g.E.G.Obj(id).Face().Name)
		}
	}
	return "[" + strings.Join(out, ", ") + "]"
}

// named is actionStrings with each source's card name.
func (g *GorgeSide) named(as []Canon) []string {
	out := actionStrings(as)
	for i, a := range as {
		if id, ok := g.object(a.Src()); ok {
			out[i] += "=" + g.E.G.Obj(id).Face().Name
		}
	}
	return out
}

// kernelLine is one play completed on a fork of the kernel.
type kernelLine struct {
	answers []Canon    // the answers after the play itself
	kinds   []DKind    // the decision each answered
	printed []int      // the printed place of the mode each answer chose, -1 for any other answer
	used    []Ref      // the payer's permanents tapped or gone since
	end     Projection // the position at the next priority
	spent   bool       // a token made since (Skittering Precursor's Spawn) is gone or tapped again: it paid
	opts    [][]Canon  // what each answer was chosen from
	proof   *handProof // set: the questions must be the same too, and the side that reached end goes here (handproof.go)
	again   string     // how a question differed when asked a second time
}

// kernelLine makes play a on a fork of r and answers what it asks: with the
// given answers, or at random (several tries). nil: the play was reversed, the
// game stopped, or an answer was not offered.
func (b *botMenu) kernelLine(r *realSide, a Canon, answers []Canon, bot bool) *kernelLine {
	return b.line(r, a, answers, bot, bot)
}

// line is kernelLine, answering at random or not, on the bot settings or the lockstep's own.
func (b *botMenu) line(r *realSide, a Canon, answers []Canon, random, bot bool) *kernelLine {
	tries := 24
	if !random {
		tries = 1
	}
	var start Projection
	r.Project(&start)
	p := r.d.Player
	for range tries {
		f := r.fork(bot)
		if d := f.Step(); !slices.Contains(d.Options, a) {
			return nil
		}
		src := f.actionSource(a)
		f.s.ClearHeld()
		f.Apply(a)
		ln := &kernelLine{}
		ok := false
		for i := 0; i < 80; i++ {
			d := f.Step()
			if d.Kind == DNone {
				over, _ := f.s.Terminal()
				ok = over && f.s.StallReason() == 0
				break
			}
			if d.Kind == DPriority {
				ok = random || i == len(answers)
				break
			}
			if bot {
				if ln.again = b.askAgain(f); ln.again != "" {
					return ln
				}
			}
			var c Canon
			if random {
				c = d.Options[b.intn(len(d.Options))]
			} else {
				if i >= len(answers) || !slices.Contains(d.Options, answers[i]) {
					break
				}
				c = answers[i]
			}
			ln.add(f, &d, c)
			f.Apply(c)
		}
		if f.s.Held(src) && b.strict {
			return nil
		}
		if !ok || f.s.Held(src) {
			continue
		}
		f.Project(&ln.end)
		ln.useOf(&start, p)
		return ln
	}
	return nil
}

func (r *realSide) actionSource(c Canon) dirac.Obj {
	for i, x := range r.opts {
		if x == c {
			return dirac.Obj(r.d.Options[i].Source())
		}
	}
	return dirac.NoObj
}

// replayByHand is replayInOrders, and if that reports a difference, once more with the order numbers of one source's two
// waiting triggers exchanged. Never for a proof of a legal payment (ln.proof): that must give the kernel's own answers.
func (g *GorgeSide) replayByHand(r *realSide, a Canon, ln *kernelLine) (skipped string, div *Divergence) {
	skipped, div = g.replayInOrders(r, a, ln)
	if ln.proof != nil {
		return skipped, div
	}
	if twin := ln.twinTriggersSwapped(); div != nil && twin != nil {
		if why, again := g.replayInOrders(r, a, twin); why == "" && again == nil {
			return "", nil
		}
	}
	return skipped, div
}

// replayInOrders is replayByHandAsNumbered, and if that found no way before its clones ran out, once more with the sources' sacrifices
// tried first: with several Eldrazi Spawns under Path of Annihilation only the first order comes to an end in time, with one Spawn
// beside many lands (Nyxborn Hydra for X = 7) only the second.
func (g *GorgeSide) replayInOrders(r *realSide, a Canon, ln *kernelLine) (skipped string, div *Divergence) {
	skipped, div = g.replayByHandAsNumbered(r, a, ln)
	if skipped == "" && div == nil || !g.ranOut {
		return skipped, div
	}
	g.sacsFirst = true
	defer func() { g.sacsFirst = false }()
	if why, again := g.replayByHandAsNumbered(r, a, ln); why == "" && again == nil {
		return "", nil
	}
	return skipped, div
}

// twinTriggersSwapped is ln with the two order numbers of one source's two waiting triggers exchanged; nil when ln orders no such
// pair. The number is the trigger's place among that source's waiting triggers in the order the engine queued them, which means
// nothing in the rules: the player orders them as they like (CR 603.3b). gorge can queue a payment's sacrifice trigger and the
// target's trigger the other way round from the kernel, by hand or inside the cast, so the same choice carries the other number.
// The end position must still match exactly. What this can't see is a kernel that stacks such a pair against the order picked;
// the lockstep's own trigger orders compare that.
func (ln *kernelLine) twinTriggersSwapped() *kernelLine {
	for _, x := range ln.answers {
		if x.Kind() != ActOrder || x.Mode() != 1 {
			continue
		}
		l := *ln
		l.answers = slices.Clone(ln.answers)
		for i, y := range l.answers {
			if y.Kind() == ActOrder && y.Src() == x.Src() && y.Mode() < 2 {
				l.answers[i] = Pack(ActOrder, y.Src(), y.Tgt(), 1-y.Mode())
			}
		}
		return &l
	}
	return nil
}

// handTapEndedGame is tapByHand's note that a source tapped by hand ended the game.
const handTapEndedGame = "tapping by hand ended the game"

// replayByHand looks for a way to tap the line's sources by hand on a clone of
// gorge, make play a with the line's answers and reach the line's end. skipped
// names why the comparison could not be made.
func (g *GorgeSide) replayByHandAsNumbered(r *realSide, a Canon, ln *kernelLine) (skipped string, div *Divergence) {
	budget := botMenuClones
	short := false // the search by hand ran out of clones
	g.proving, g.cut = ln.proof != nil, false
	defer func() { g.proving, g.ranOut = false, short || g.cut }()
	// A permanent the play itself taps or sacrifices (its own source, a convoke
	// or crew pick) can also be a mana source: it is tapped by hand in the first
	// attempt and left to the play in the second.
	inPlay := map[Ref]bool{a.Src(): true}
	for _, c := range ln.answers {
		inPlay[c.Src()] = true
	}
	var all, less []state.ObjID
	gone, left := map[state.ObjID]bool{}, map[state.ObjID]bool{} // left: with those that are no source themselves
	offered := g.manaSources()
	for _, u := range ln.used {
		id, ok := g.object(u)
		if !ok {
			continue
		}
		left[id] = ln.end.Cards[u].Zone != uint8(state.ZBattlefield)
		if !offered[id] {
			continue
		}
		all = append(all, id)
		gone[id] = left[id]
		if !inPlay[u] {
			less = append(less, id)
		}
	}
	sac, _ := chooseCode("sacrifice")
	for _, x := range ln.answers {
		if id, ok := g.object(x.Src()); ok && x.Kind() == ActChoose+CanonKind(sac) {
			left[id] = true // it can be back by the line's end (Obstinate Gargoyle persists)
		}
	}
	// A creature is tapped for mana before Phyrexian Tower takes it.
	for _, ids := range [][]state.ObjID{all, less} {
		slices.SortStableFunc(ids, func(x, y state.ObjID) int {
			switch {
			case gone[x] == gone[y]:
				return 0
			case gone[x]:
				return -1
			}
			return 1
		})
	}
	sets := [][]state.ObjID{less}
	if len(all) != len(less) {
		sets = append(sets, all)
	}
	plainSets := len(sets)
	// The sources that sacrifice another permanent also once after the rest: a land has every land type only while Omo, Queen of
	// Vesuva is there, so it makes its {R} before Phyrexian Tower takes Omo.
	for _, set := range slices.Clone(sets) {
		late := slices.Clone(set)
		slices.SortStableFunc(late, func(x, y state.ObjID) int { return g.sacrificesAnother(x) - g.sacrificesAnother(y) })
		if !slices.Equal(late, set) {
			sets = append(sets, late)
		}
	}
	best := &Divergence{What: "botmenu", Field: "not offered by gorge", Detail: "gorge does not offer the play once its sources are tapped by hand"}
	rank := 0
	foreign := ""
	done := false
	for i, set := range sets {
		if i == plainSets {
			budget = botMenuClones
		}
		g.tapByHand(set, left, &budget, func(c *GorgeSide) bool {
			n, d := c.finishLine(a, ln)
			if d == nil {
				done = true
				return false
			}
			if n > rank {
				rank, best = n, d
			}
			return true
		}, &foreign)
		if done {
			return "", nil
		}
		short = short || budget < 0
	}
	if n, d := g.payInside(a, ln, less, all, gone, left); d == nil {
		if ln.proof != nil {
			ln.proof.inside = true
		}
		return "", nil
	} else if n > rank {
		best = d
	}
	if sw := ln.sacsSwapped(); sw != nil && ln.proof == nil {
		if _, d := g.payInside(a, sw, less, all, gone, left); d == nil {
			return "", nil
		}
	}
	if ln.spent && !g.proving && g.payAfterTriggers(a, ln, all, left, offered) {
		return "", nil
	}
	if foreign == handTapEndedGame && a.Kind() == ActSpecial && ln.end.Over && ln.end.Winner != int8(g.E.Pending().Player) && !g.payableUnhurt(a) {
		// gorge pays a turn-up from mana that floats already, so a payment
		// that kills its payer (a manifested Ulamog's {10} at 1 life with
		// Barbarian Ring) loses the game before it, not in it: the same end
		return "the payment of a turn-up kills its payer: " + g.playName(a), nil
	}
	if best.Field != "error" && best.Field != "panic" && !g.proving && len(all) > botMenuCrowd && (g.cut || budget < 0) {
		return botMenuCrowded + ": " + g.playName(a), nil // of the many ways to use the sources too few were tried for a difference to be a fault
	}
	if best.Field == "error" || best.Field == "panic" || material(best.Diff) {
		return "", best
	}
	if foreign != "" {
		return foreign, nil
	}
	// What is left is a play gorge doesn't offer, asks about in another way, or
	// ends with other mana and taps. gorge offers a play only when the floating mana pays it with no help from
	// improvise or convoke, and it prices the play after a Treasure is gone:
	// tapping by hand cannot make such a payment, which the rules allow inside
	// the cast (CR 601.2f-h).
	name := g.playName(a)
	convoke, _ := chooseCode("convoke")
	if slices.ContainsFunc(ln.answers, func(c Canon) bool { return c.Kind() == ActChoose+CanonKind(convoke) }) {
		return "improvise or convoke pays a part: " + name, nil
	}
	if len(gone) > 0 && best.Field != "answer" && slices.Contains(slices.Collect(maps.Values(gone)), true) {
		return "a sacrificed source can change the price: " + name, nil
	}
	if budget <= 0 {
		return "too many ways to tap the sources", nil
	}
	return "", best
}

// sacrificesAnother is 1 for a permanent with a printed mana ability that costs the sacrifice of another one (Phyrexian Tower), else 0.
func (g *GorgeSide) sacrificesAnother(id state.ObjID) int {
	if o := g.E.G.Obj(id); o != nil && o.Face() != nil {
		for _, sa := range o.Face().Abilities {
			if cost := sa.ParamStr(cards.PKCost); cards.IsManaAbilitySA(sa) && strings.Contains(cost, "Sac<") && !strings.Contains(cost, "Sac<1/CARDNAME>") {
				return 1
			}
		}
	}
	return 0
}

// payableUnhurt reports whether gorge offers a once every source that costs no
// life was tapped by hand: then no payment had to hurt the payer.
func (g *GorgeSide) payableUnhurt(a Canon) bool {
	c := g.probe()
	p := c.E.Pending().Player
	life := c.E.G.Players[p].Life
	tried := map[state.ObjID]bool{}
	for {
		d := c.E.Pending()
		i := slices.IndexFunc(d.Options, func(o decision.Option) bool { return o.Kind == "activate" && !tried[o.Obj] })
		if i < 0 {
			return slices.Contains(c.Step().Options, a)
		}
		tried[d.Options[i].Obj] = true
		t := c.probe()
		err := t.submit(decision.Intent{Seq: d.Seq, Player: p, Choices: []int{d.Options[i].Index}})
		for n := 0; err == nil && n < 8 && !t.E.G.Over; n++ {
			q := t.E.Pending()
			if q == nil || q.Kind != decision.KChoose || q.Player != p {
				break
			}
			in := decision.Intent{Seq: q.Seq, Player: p}
			for j := range min(max(q.Min, 1), len(q.Options)) {
				in.Choices = append(in.Choices, q.Options[j].Index)
			}
			err = t.submit(in)
		}
		if q := t.E.Pending(); err == nil && !t.E.G.Over && q != nil && q.Kind == decision.KPriority && q.Player == p && t.E.G.Players[p].Life >= life {
			c = t
		}
	}
}

// payAfterTriggers reports whether gorge reaches the line's end when the triggers of the
// sources tapped by hand resolve before the play and what they made pays too: Phyrexian
// Tower takes Skittering Precursor, whose Eldrazi Spawn then makes the last {C}.
func (g *GorgeSide) payAfterTriggers(a Canon, ln *kernelLine, ids []state.ObjID, gone, offered map[state.ObjID]bool) (found bool) {
	budget := botMenuClones
	foreign := ""
	stack := len(g.E.G.Stack)
	p := g.E.Pending().Player
	g.tapByHand(ids, gone, &budget, func(c *GorgeSide) bool {
		if len(c.E.G.Stack) == stack {
			return true
		}
		t := c.probe()
		for range 40 {
			if d := t.Step(); d.Kind != DPriority {
				return true
			}
			if len(t.E.G.Stack) == stack && t.E.Pending().Player == p {
				break
			}
			t.Apply(Pack(ActPass, RefNone, RefNone, 0))
		}
		if len(t.E.G.Stack) != stack || t.E.Pending() == nil || t.E.Pending().Player != p {
			return true
		}
		var made []state.ObjID
		again := map[state.ObjID]bool{}
		for _, o := range t.E.Pending().Options {
			if o.Kind == "activate" && !offered[o.Obj] && !again[o.Obj] {
				made, again[o.Obj] = append(made, o.Obj), true
			}
		}
		t.tapByHand(made, again, &budget, func(c *GorgeSide) bool {
			_, d := c.finishLine(a, ln)
			found = d == nil
			return !found
		}, &foreign)
		return !found
	}, &foreign)
	return found
}

// payInside makes play a with the line's answers before it is paid and taps the line's
// sources in the window gorge then opens (CR 601.2b-h). A source tapped by hand before
// the play can be in another place than the play finds it: an Eldrazi Spawn may be its
// target and then be sacrificed for its mana. The sources that stay are tapped by hand
// first, or, in a second round, inside the play too. Tapped first, Phyrexian Tower can also
// take a permanent of left that makes no mana itself (Drownyard Lurker for Gravedig, whose
// trigger then resolves before the cast). n and div are finishLine's, of the try that came
// furthest.
func (g *GorgeSide) payInside(a Canon, ln *kernelLine, less, all []state.ObjID, gone, left map[state.ObjID]bool) (n int, div *Divergence) {
	budget := botMenuClones
	foreign := ""
	n, div = -1, botDiv("not offered by gorge", "gorge does not offer the play, whatever pays it", nil, nil)
	more := false // the window stays open once the cost is paid: the kernel's payment made more mana than it needed
	inside := func(c *GorgeSide, ids []state.ObjID) bool {
		// The window's asks have no fixed number, so a way through them is a list of
		// choices, one for each ask; the next way changes the last one that can change.
		for way := []int(nil); ; {
			if budget--; budget < 0 {
				g.cut = true
				return false
			}
			t := c.probe()
			if !t.E.PoseUnpaid() {
				return true
			}
			t.unpaid = true
			used := map[state.ObjID]bool{}
			if more {
				t.E.UnpaidWindowOpen()
			}
			var many []int
			t.pick = func(n int) int {
				k := len(many)
				if many = append(many, n); k == len(way) {
					way = append(way, 0)
				}
				return way[k]
			}
			t.manual = func(d *decision.Decision) []int {
				from := ids
				if more { // a source is used again only where the kernel's payment lost it: tapped, then sacrificed
					from = slices.DeleteFunc(slices.Clone(ids), func(id state.ObjID) bool { return used[id] && !gone[id] })
				}
				ps := windowPicks(t.inOrder(d), from)
				if len(ps) == 0 {
					return nil
				}
				p := ps[t.pick(len(ps))]
				for _, o := range d.Options {
					if o.Kind == "activate" && slices.Contains(p, o.Index) {
						used[o.Obj] = true
					}
				}
				return p
			}
			m, d := t.finishLine(a, ln)
			if d == nil {
				n, div = m, nil
				return false
			}
			if m > n {
				n, div = m, d
			}
			way = way[:min(len(way), len(many))]
			for len(way) > 0 && way[len(way)-1]+1 >= many[len(way)-1] {
				way = way[:len(way)-1]
			}
			if len(way) == 0 {
				return true
			}
			way[len(way)-1]++
		}
	}
	var stay []state.ObjID
	for _, id := range less {
		if !gone[id] {
			stay = append(stay, id)
		}
	}
	if len(stay) > 0 && len(stay) < len(all) {
		for _, lost := range []map[state.ObjID]bool{gone, left} { // left only then: a wider search can use up its clones
			hand := botMenuClones
			g.tapByHand(stay, lost, &hand, func(c *GorgeSide) bool { return inside(c, all) }, &foreign)
			if div == nil {
				return n, nil
			}
			budget = botMenuClones
			if maps.Equal(gone, left) {
				break
			}
		}
	}
	// The sources pay in the window's order until the cost is paid, and which of them stays untapped then depends on it: each
	// comes first once.
	for _, more = range []bool{false, true} {
		for i := range max(len(all), 1) {
			if i >= 3 && len(all) > botMenuCrowd && g.cut && !g.proving {
				break // minutes otherwise: a Kozilek's Command for 20 paid by eight Spawns tapped and then sacrificed
			}
			if inside(g.probe(), append(slices.Clone(all[min(i, len(all)):]), all[:min(i, len(all))]...)); div == nil {
				return n, nil
			}
			budget = botMenuClones
		}
	}
	return n, div
}

// inOrder is d with a source's mana abilities that sacrifice it moved behind its others: an Eldrazi Spawn under Path of
// Annihilation is tapped and then sacrificed, and the other way round loses the tap. gorge lists the sacrifice first, and with four
// Spawns a search ran out of clones before it came to the other order. Only the order in which the ways are tried changes. With sacsFirst it is d.
func (g *GorgeSide) inOrder(d *decision.Decision) *decision.Decision {
	sac := func(o decision.Option) bool { return o.Kind == "mana" && strings.HasPrefix(o.Label, "Sacrifice") }
	if g.sacsFirst || !slices.ContainsFunc(d.Options, sac) {
		return d
	}
	t := *d
	t.Options = slices.Clone(d.Options)
	slices.SortStableFunc(t.Options, func(x, y decision.Option) int {
		switch {
		case sac(x) == sac(y):
			return 0
		case sac(x):
			return 1
		}
		return -1
	})
	return &t
}

// windowPicks are the answers to a payment window's ask that use the first of ids it
// still offers, or, to the colours a source just used can make, all of them.
func windowPicks(d *decision.Decision, ids []state.ObjID) (ps [][]int) {
	source := func(o decision.Option) bool { return o.Kind == "activate" || o.Kind == "mana" && d.ManaPayment != nil }
	if slices.ContainsFunc(d.Options, source) {
		for _, id := range ids {
			for _, o := range d.Options {
				if source(o) && o.Obj == id {
					ps = append(ps, []int{o.Index})
				}
			}
			if len(ps) > 0 {
				return ps
			}
		}
	}
	if slices.ContainsFunc(d.Options, func(o decision.Option) bool { return o.Kind != "mana" }) || d.ManaPayment != nil {
		for _, o := range d.Options {
			if o.Kind == "done" {
				return [][]int{{o.Index}}
			}
		}
		return nil
	}
	var pick func(from int, in []int)
	pick = func(from int, in []int) {
		if len(in) == max(d.Min, 1) {
			ps = append(ps, slices.Clone(in))
			return
		}
		for j := from; j < len(d.Options); j++ {
			pick(j+1, append(in, d.Options[j].Index))
		}
	}
	pick(0, nil)
	return ps
}

// material reports whether a position differs in more than mana, taps and the
// order of a graveyard, which depend on how and in which order sources were used.
func material(diff []string) bool {
	return slices.ContainsFunc(diff, func(d string) bool {
		f, v, _ := strings.Cut(d, ": ")
		if strings.HasSuffix(f, ".Flags") {
			var x, y uint16
			_, err := fmt.Sscanf(v, "ref=%d kernel=%d", &x, &y)
			return err != nil || (x^y)&^FTapped != 0
		}
		return !strings.HasPrefix(f, "Pool") && !strings.HasSuffix(f, ".Pos")
	})
}

// manaSources are the permanents with a mana ability gorge offers at its
// pending priority decision.
func (g *GorgeSide) manaSources() map[state.ObjID]bool {
	m := map[state.ObjID]bool{}
	for _, o := range g.E.Pending().Options {
		if o.Kind == "activate" {
			m[o.Obj] = true
		}
	}
	return m
}

// tapByHand taps ids in order on clones of g, over every choice of ability and
// colour (a permanent in gone may be used a second time: an Eldrazi Spawn that
// taps for mana and is then sacrificed for more, and one that is there with false must stay), and calls leaf with a clone at the next priority, once for each pool;
// leaf returns false to stop. foreign names a decision that is no part of
// tapping for mana (a trigger's), which gives that way up.
func (g *GorgeSide) tapByHand(ids []state.ObjID, gone map[state.ObjID]bool, budget *int, leaf func(*GorgeSide) bool, foreign *string) {
	p := g.E.Pending().Player
	stack := len(g.E.G.Stack)
	seen := map[string]bool{}
	var walk func(c *GorgeSide, i int, again bool) bool
	walk = func(c *GorgeSide, i int, again bool) bool {
		d := c.E.Pending()
		if c.E.G.Over || d == nil {
			*foreign = handTapEndedGame
			return true
		}
		if d.Kind == decision.KPriority && d.Player == p {
			for id, may := range gone {
				if o := c.E.G.Obj(id); !may && (o == nil || o.Zone != state.ZBattlefield) {
					return true // the line only taps it (an Eldrazi Spawn under Path of Annihilation): no way to the same end
				}
			}
			if len(c.E.G.Stack) != stack {
				*foreign = "a mana source's trigger waits under the play" // an ability or an instant can be played over it
			}
			// The same pool can have cost different amounts of energy, life or counters: which source made which colour.
			// So can what Phyrexian Tower took, with its triggers waiting on the stack.
			key := fmt.Sprint(i, again, c.E.G.Players[p].Pool, c.E.G.Players[p].Life, c.E.G.Players[p].Counters)
			for _, id := range c.E.G.Stack[min(stack, len(c.E.G.Stack)):] {
				if o := c.E.G.Obj(id); o != nil {
					key += fmt.Sprint(" on ", o.Source, o.Targets) // the order the triggers wait in counts too
				}
			}
			for _, id := range slices.Sorted(maps.Keys(gone)) {
				if o := c.E.G.Obj(id); o == nil || o.Zone != state.ZBattlefield {
					key += fmt.Sprint(" ", id)
				}
			}
			if seen[key] {
				return true
			}
			seen[key] = true
			if i > 0 && again {
				// the last source may be used once more
				for _, o := range d.Options {
					if o.Kind == "activate" && o.Obj == ids[i-1] {
						if *budget--; *budget < 0 {
							return false
						}
						n := c.probe()
						if n.submit(decision.Intent{Seq: d.Seq, Player: p, Choices: []int{o.Index}}) == nil && !walk(n, i, false) {
							return false
						}
					}
				}
			}
			if i == len(ids) {
				if !leaf(c.probe()) { // (it plays on, and c is used below)
					return false
				}
				// what the sources brought meanwhile pays too: a token (Skittering Precursor's Eldrazi Spawn), once both
				// players have passed and the trigger that makes it has resolved
				for _, o := range d.Options {
					if o.Kind == "activate" && g.E.G.Obj(o.Obj) == nil {
						if *budget--; *budget < 0 {
							return false
						}
						n := c.probe()
						if n.submit(decision.Intent{Seq: d.Seq, Player: p, Choices: []int{o.Index}}) == nil && !walk(n, i, false) {
							return false
						}
					}
				}
				waiting := len(c.E.G.Stack)
				if waiting <= stack || g.proving { // a payment passes no priority (CR 601.2g)
					return true
				}
				if *budget--; *budget < 0 {
					return false
				}
				// a trigger that asks as it resolves (Arcbound Condor's modular) is answered each way
				var settle func(n *GorgeSide) bool
				settle = func(n *GorgeSide) bool {
					for len(n.E.G.Stack) == waiting && !n.E.G.Over {
						d := n.E.Pending()
						if d == nil {
							return true
						}
						if d.Kind != decision.KPriority {
							if d.Min > 1 || len(d.Options) > 4 {
								return true
							}
							for _, o := range d.Options {
								if *budget--; *budget < 0 {
									return false
								}
								t := n.probe()
								if t.submit(decision.Intent{Seq: d.Seq, Player: d.Player, Choices: []int{o.Index}}) == nil && !settle(t) {
									return false
								}
							}
							return true
						}
						j := slices.IndexFunc(d.Options, func(o decision.Option) bool { return o.Kind == "pass" })
						if j < 0 || n.submit(decision.Intent{Seq: d.Seq, Player: d.Player, Choices: []int{d.Options[j].Index}}) != nil {
							return true
						}
					}
					// on another player's turn that player has priority first (CR 117.3b), and passes
					for d := n.E.Pending(); d != nil && d.Kind == decision.KPriority && d.Player != p && len(n.E.G.Stack) == waiting-1 && !n.E.G.Over; d = n.E.Pending() {
						j := slices.IndexFunc(d.Options, func(o decision.Option) bool { return o.Kind == "pass" })
						if j < 0 || n.submit(decision.Intent{Seq: d.Seq, Player: d.Player, Choices: []int{d.Options[j].Index}}) != nil {
							return true
						}
					}
					return walk(n, i, false)
				}
				return settle(c.probe())
			}
			for _, o := range d.Options {
				if o.Kind == "activate" && o.Obj == ids[i] {
					if *budget--; *budget < 0 {
						return false
					}
					n := c.probe()
					if n.submit(decision.Intent{Seq: d.Seq, Player: p, Choices: []int{o.Index}}) == nil && !walk(n, i+1, gone[ids[i]]) {
						return false
					}
				}
			}
			return !gone[ids[i]] || walk(c, i+1, false) // another source sacrifices it
		}
		if d.Kind == decision.KChoose && d.Player == p && d.Max == 1 && slices.ContainsFunc(d.Options, func(o decision.Option) bool { return o.Kind == "sacrifice" }) {
			// what Phyrexian Tower takes: the line's
			for _, o := range d.Options {
				if o.Kind == "sacrifice" && gone[o.Obj] {
					if *budget--; *budget < 0 {
						return false
					}
					n := c.probe()
					s := handSacrifice{id: o.Obj}
					for _, x := range d.Options {
						if x.Kind == "sacrifice" {
							s.from = append(s.from, x.Obj)
						}
					}
					n.handSac = append(slices.Clip(n.handSac), s)
					if n.submit(decision.Intent{Seq: d.Seq, Player: p, Choices: []int{o.Index}}) == nil && !walk(n, i, again) {
						return false
					}
				}
			}
			return true
		}
		if d.Kind == decision.KTriggerOrder && d.Player == p && len(d.Options) <= 4 {
			// the triggers one source set off, in every order
			var order func(in []int) bool
			order = func(in []int) bool {
				if len(in) == len(d.Options) {
					if *budget--; *budget < 0 {
						return false
					}
					t := c.probe()
					return t.submit(decision.Intent{Seq: d.Seq, Player: p, Choices: slices.Clone(in)}) != nil || walk(t, i, again)
				}
				for _, o := range d.Options {
					if !slices.Contains(in, o.Index) && !order(append(in, o.Index)) {
						return false
					}
				}
				return true
			}
			return order(nil)
		}
		if (d.Kind == decision.KTarget || d.Kind == decision.KModes) && d.Player == p && d.Max == 1 {
			// the target of a trigger a source set off (Thought-Knot Seer sacrificed), or its mode (Genku, Future Shaper)
			for _, o := range d.Options {
				if *budget--; *budget < 0 {
					return false
				}
				n := c.probe()
				if n.submit(decision.Intent{Seq: d.Seq, Player: p, Choices: []int{o.Index}}) == nil && !walk(n, i, again) {
					return false
				}
			}
			return true
		}
		if d.Kind == decision.KChoose && d.Player == p && d.ResumeKind == "reveal_pick" {
			// Rosheen, Roaring Prophet: every card it can show, the one about to be cast included, then fewer
			for n := min(d.Max, len(d.Options)); n >= max(d.Min, 1); n-- {
				if *budget--; *budget < 0 {
					return false
				}
				var in []int
				for _, o := range d.Options[:n] {
					in = append(in, o.Index)
				}
				t := c.probe()
				if t.submit(decision.Intent{Seq: d.Seq, Player: p, Choices: in}) == nil && !walk(t, i, again) {
					return false
				}
			}
			return true
		}
		if d.Kind != decision.KChoose || d.Player != p || len(d.Options) == 0 || slices.ContainsFunc(d.Options, func(o decision.Option) bool { return o.Kind != "mana" }) {
			*foreign = fmt.Sprintf("tapping by hand asks a %v", d.Kind)
			return true
		}
		d = c.inOrder(d)
		var pick func(from int, in []int) bool
		pick = func(from int, in []int) bool {
			if len(in) == max(d.Min, 1) {
				if *budget--; *budget < 0 {
					return false
				}
				n := c.probe()
				return n.submit(decision.Intent{Seq: d.Seq, Player: p, Choices: slices.Clone(in)}) != nil || walk(n, i, again)
			}
			for j := from; j < len(d.Options); j++ {
				if !pick(j+1, append(in, d.Options[j].Index)) {
					return false
				}
			}
			return true
		}
		return pick(0, nil)
	}
	walk(g.probe(), 0, false)
}

// handSacrifice is what a source tapped by hand sacrificed, and the permanents it was chosen from.
type handSacrifice struct {
	id   state.ObjID
	from []state.ObjID
}

// otherChoices says how s was chosen from other permanents than the kernel's opts, "" for the same. Sources are not used in the
// same order on both sides, so a permanent that is gone at the line's end can be on one list alone.
func (c *GorgeSide) otherChoices(s handSacrifice, opts []Canon, end *Projection) string {
	left := func(r int) bool { return r < 0 || end.Cards[r].Zone != uint8(state.ZBattlefield) }
	for _, id := range s.from {
		if r := slices.Index(c.id.obj[:], id); !left(r) && !slices.ContainsFunc(opts, func(o Canon) bool { return int(o.Src()) == r }) {
			return "is chosen on dirac from a list without " + c.E.G.Obj(id).Face().Name
		}
	}
	for _, o := range opts {
		if o.Kind() == ActDone {
			return "can be declined on dirac"
		}
		if id, ok := c.object(o.Src()); ok && !left(int(o.Src())) && !slices.Contains(s.from, id) {
			return "is chosen on dirac from a list with " + c.E.G.Obj(id).Face().Name
		}
	}
	return ""
}

// choicesLeft counts what s can have been chosen from when the kernel didn't ask: a permanent that the line gave away by an answer
// is no choice any more, if s was still there then, so on that answer's list.
func (c *GorgeSide) choicesLeft(s handSacrifice, ln *kernelLine) int {
	sac, _ := chooseCode("sacrifice")
	is := func(x Canon, id state.ObjID) bool {
		o, ok := c.object(x.Src())
		return ok && o == id && x.Kind() == ActChoose+CanonKind(sac)
	}
	n := 0
	for _, id := range s.from {
		given := false
		for i, x := range ln.answers {
			given = given || id != s.id && is(x, id) && slices.ContainsFunc(ln.opts[i], func(o Canon) bool { return is(o, s.id) })
		}
		if !given {
			n++
		}
	}
	return n
}

// finishLine makes a with the line's answers on c and compares the position.
// The number says how far it came: 1 the play was offered, 2+i answer i was, a
// larger one the position differs.
func (c *GorgeSide) finishLine(a Canon, ln *kernelLine) (rank int, div *Divergence) {
	line, byHand := ln, slices.Clone(c.handSac)
	if len(ln.answers) > 0 { // what a source took while it was tapped by hand is answered
		sac, _ := chooseCode("sacrifice")
		l := *ln
		l.answers, l.kinds, l.printed, l.opts = nil, nil, nil, nil
		for i, x := range ln.answers {
			id, ok := c.object(x.Src())
			if o := c.E.G.Obj(id); ok && o != nil && x.Kind() == ActChoose+CanonKind(sac) {
				// once for each time: Obstinate Gargoyle persists, and is then the emerge cost's sacrifice too
				j := slices.IndexFunc(byHand, func(s handSacrifice) bool { return s.id == id })
				if ln.proof != nil && j >= 0 {
					if why := c.otherChoices(byHand[j], ln.opts[i], &ln.end); why != "" {
						return 1, botDiv("choices", fmt.Sprintf("answer %d, %v, %s", i, c.named([]Canon{x}), why), nil, nil)
					}
				}
				if j >= 0 {
					byHand = slices.Delete(byHand, j, j+1)
					continue
				}
				if o.Zone != state.ZBattlefield {
					if ln.proof != nil {
						return 1, botDiv("answer", fmt.Sprintf("gorge never asks for %v", c.named([]Canon{x})), nil, nil)
					}
					continue
				}
			}
			l.answers, l.kinds = append(l.answers, x), append(l.kinds, ln.kinds[i])
			l.printed, l.opts = append(l.printed, ln.printed[i]), append(l.opts, ln.opts[i])
		}
		ln = &l
	}
	if ln.proof != nil {
		for _, s := range byHand {
			if c.choicesLeft(s, line) > 1 {
				return 1, botDiv("answer", fmt.Sprintf("the kernel never asks what a source sacrifices: gorge took %s", c.E.G.Obj(s.id).Face().Name), nil, nil)
			}
		}
	}
	defer func() {
		if x := recover(); x != nil {
			rank, div = 2000, botDiv("panic", fmt.Sprint(x), nil, nil)
			if ln.proof != nil {
				ln.proof.panicked = fmt.Sprint(x)
			}
		}
	}()
	d := c.Step()
	if d.Kind != DPriority || !slices.Contains(d.Options, a) {
		if d.Kind == DPriority && c.activateMana(a) {
			return c.endLine(ln)
		}
		return 0, botDiv("not offered by gorge", "gorge does not offer the play once its sources are tapped by hand", nil, nil)
	}
	// A card with a printed flashback and a granted one (Sphinx of Forgotten Lore) is two casts in gorge, which lockstep reads as one:
	// the printed. The bots' one cast takes the cheaper. Two casts whose modes the shared code has no number for (Six's retrace of a
	// card with emerge: for its mana cost, or for its emerge cost) read as one the same way.
	if a.Kind() == ActCast {
		if id, ok := c.object(a.Src()); ok {
			for _, o := range c.E.Pending().Options {
				flashback := o.Mode == "flashback" && o.Cost != "" && a == Pack(ActCast, a.Src(), RefNone, 2)
				_, listed := castModeCode(o.Mode)
				unlisted := !listed && a == Pack(ActCast, a.Src(), RefNone, castModeOther)
				if o.Kind != "cast" || o.Obj != id || !flashback && !unlisted {
					continue
				}
				f := c.probe()
				f.unpaid, f.manual, f.pick = c.unpaid, c.manual, c.pick
				if f.submit(decision.Intent{Seq: f.E.Pending().Seq, Player: f.E.Pending().Player, Choices: []int{o.Index}}) != nil {
					continue
				}
				if n, d := f.endLine(ln); d == nil {
					return n, nil
				}
			}
		}
	}
	c.Apply(a)
	return c.endLine(ln)
}

// activateMana makes a from gorge's own menu when it is a mana ability the bots are offered as a play (Arena of Glory's exert),
// which lockstep leaves off its menu. false: it is none, or gorge doesn't offer exactly that ability.
func (c *GorgeSide) activateMana(a Canon) bool {
	id, ok := c.object(a.Src())
	if !ok || a.Kind() != ActActivate {
		return false
	}
	o := c.E.G.Obj(id)
	if o == nil || o.Face() == nil || int(a.Mode()) >= len(o.Face().Abilities) {
		return false
	}
	sa := o.Face().Abilities[a.Mode()]
	if !cards.IsManaAbilitySA(sa) {
		return false
	}
	pick := func(want func(*decision.Option) bool) bool {
		d := c.E.Pending()
		if d == nil {
			return false
		}
		for i := range d.Options {
			if want(&d.Options[i]) {
				return c.submit(decision.Intent{Seq: d.Seq, Player: d.Player, Choices: []int{d.Options[i].Index}}) == nil
			}
		}
		return false
	}
	if !pick(func(x *decision.Option) bool { return x.Kind == "activate" && x.Obj == id }) {
		return false
	}
	// With several usable mana abilities gorge asks which. One it uses without asking could be another than a's, so that counts as
	// not offered.
	label := pay.ManaAbilityLabel(sa, pay.ChosenProducedColour(c.E.G, id))
	if !pick(func(x *decision.Option) bool { return x.Kind == "mana" && x.Obj == id && x.Label == label }) {
		return false
	}
	return !strings.Contains(sa.ParamStr(cards.PKCost), "Exert<") || c.E.G.Obj(id).ExertedThisTurn
}

// modeAnswer is mode answer x, the mode printed m-th, as c numbers it now: a mode is numbered by its place among those offered,
// and gorge also offers one with no target when X is not known yet (Kozilek's Command).
func (c *GorgeSide) modeAnswer(x Canon, m int) Canon {
	d := c.E.Pending()
	if d == nil || d.ResumeSA == nil || len(d.ResumeModes) == 0 {
		return x
	}
	names := strings.Split(d.ResumeSA.Params["Choices"], ",")
	if m >= len(names) {
		return x
	}
	if i := slices.Index(d.ResumeModes, strings.TrimSpace(names[m])); i >= 0 {
		return Pack(ActMode, RefNone, RefNone, uint8(i))
	}
	return x
}

// laterFirst is ln with the first answer from the i-th on that d can take moved to place i, over choices of kind over
// alone (what to sacrifice, how to pay a hybrid pip); ln itself if there is none.
func (ln *kernelLine) laterFirst(i int, d CDecision, over string) *kernelLine {
	kind, _ := chooseCode(over)
	for j := i; j < len(ln.answers); j++ {
		if ln.kinds[j] != d.Kind || !slices.Contains(d.Options, ln.answers[j]) {
			if ln.answers[j].Kind() != ActChoose+CanonKind(kind) {
				return ln
			}
			continue
		}
		if j == i {
			return ln
		}
		l := *ln
		l.answers = slices.Insert(slices.Delete(slices.Clone(ln.answers), j, j+1), i, ln.answers[j])
		l.kinds = slices.Insert(slices.Delete(slices.Clone(ln.kinds), j, j+1), i, ln.kinds[j])
		l.printed = slices.Insert(slices.Delete(slices.Clone(ln.printed), j, j+1), i, ln.printed[j])
		l.opts = slices.Insert(slices.Delete(slices.Clone(ln.opts), j, j+1), i, ln.opts[j])
		return &l
	}
	return ln
}

// sacsSwapped is ln with its first two answers of what to sacrifice exchanged, nil without two. The kernel asks what Phyrexian Tower
// takes before the play and what emerge takes inside it, gorge the other way round, and each creature may be on both lists.
func (ln *kernelLine) sacsSwapped() *kernelLine {
	sac, _ := chooseCode("sacrifice")
	first := -1
	for i, x := range ln.answers {
		if x.Kind() != ActChoose+CanonKind(sac) {
			continue
		}
		if first < 0 {
			first = i
			continue
		}
		l := *ln
		l.answers = slices.Clone(ln.answers)
		l.answers[first], l.answers[i] = x, ln.answers[first]
		return &l
	}
	return nil
}

// tapsOnly: opts picks permanents to tap for convoke or improvise (canon.go
// maps both to "convoke"), or none.
func tapsOnly(opts []Canon) bool {
	convoke, _ := chooseCode("convoke")
	return len(opts) > 1 && !slices.ContainsFunc(opts, func(o Canon) bool {
		return o.Kind() != ActDone && o.Kind() != ActChoose+CanonKind(convoke)
	})
}

// payAsk: opts are the solver's question which payment, its answers a permanent to sacrifice or to use at a cost, or none more.
func payAsk(opts []Canon) bool {
	sac, _ := chooseCode("sacrifice")
	tapcost, _ := chooseCode("tapcost")
	return len(opts) > 0 && !slices.ContainsFunc(opts, func(o Canon) bool {
		return o.Kind() != ActDone && o.Kind() != ActChoose+CanonKind(sac) && o.Kind() != ActChoose+CanonKind(tapcost)
	})
}

// took reports whether x names a permanent that was on the battlefield before the line and left it.
func (ln *kernelLine) took(x Canon) bool {
	return slices.Contains(ln.used, x.Tgt()) && ln.end.Cards[x.Tgt()].Zone != uint8(state.ZBattlefield)
}

// endLine gives the line's answers once its play is made and compares the position; the number is finishLine's.
// The line's answers stop at the next priority decision, whose plays nothing reads: planning their payments there cost
// minutes on a large board, once for each way to pay.
func (c *GorgeSide) endLine(ln *kernelLine) (rank int, div *Divergence) {
	c.atEnd = true
	sac, _ := chooseCode("sacrifice")
	tapcost, _ := chooseCode("tapcost")
	// What a source takes for its mana gorge asks inside the payment, where the line has the answer
	// at another place or, picked by the kernel, not at all: payInside tries each.
	var took, skipped []Canon // the sacrifices chosen there, and the line's that gorge had no question for in their place
	// auto: the options the line lost with no answer that gives them away, so the kernel chose them itself for a source.
	auto := func(opts []Canon) (out []Canon) {
		for _, o := range opts {
			if slices.Contains(ln.used, o.Src()) && ln.end.Cards[o.Src()].Zone != uint8(state.ZBattlefield) && !slices.Contains(ln.answers, o) {
				out = append(out, o)
			}
		}
		return out
	}
	taken := func(d CDecision, want Canon) CDecision {
		for c.pick != nil && len(d.Options) > 0 && !slices.ContainsFunc(d.Options, func(o Canon) bool { return o.Kind() != ActChoose+CanonKind(sac) }) {
			from, skip := d.Options, 0
			if slices.Contains(d.Options, want) {
				// Imskir Iron-Eater's own ability sacrifices an artifact, and Phyrexian Tower asks first and takes Imskir: the line's
				// one answer is on both lists.
				if from, skip = auto(d.Options), 1; len(from) == 0 || ln.proof != nil {
					break
				}
			}
			n := c.pick(len(from)+skip) - skip
			if n < 0 {
				break // want answers this question
			}
			took = append(took, from[n])
			c.Apply(from[n])
			d = c.Step()
		}
		return d
	}
	for i := range ln.answers {
		d := c.Step()
		if c.manual != nil {
			// A play paid inside its window asks what a mana ability costs (Phyrexian Tower's sacrifice) after its own
			// targets (CR 601.2c, 601.2g); the kernel asks it first.
			ln = ln.laterFirst(i, d, "sacrifice")
		}
		if tapsOnly(d.Options) {
			// gorge asks what convoke taps before it asks how each hybrid pip is paid; the kernel announces the pips
			// first (CR 601.2b, 601.2g).
			ln = ln.laterFirst(i, d, "pay")
		}
		x := ln.answers[i]
		d = taken(d, x)
		if c.manual != nil && ln.proof == nil && d.Kind == DModes && ln.kinds[i] != DModes && slices.Contains(d.Options, Pack(ActDone, RefNone, RefNone, 0)) {
			// While nothing is paid gorge still asks for a further mode whose cost the mana can't reach
			// (Collective Resistance's escalate); the kernel doesn't ask, so none is chosen.
			c.Apply(Pack(ActDone, RefNone, RefNone, 0))
			d = taken(c.Step(), x)
		}
		if m := ln.printed[i]; m >= 0 && d.Kind == DModes {
			x = c.modeAnswer(x, m)
		}
		if x.Kind() == ActDone && !slices.Contains(d.Options, x) && (ln.proof == nil || tapsOnly(ln.opts[i])) {
			continue // an optional pick (convoke, improvise) with nothing left to pick once the mana floats
		}
		if dirac.DebugSolver && ln.proof == nil && (d.Kind == DTarget || d.Kind == DTriggerOrder) && ln.kinds[i] == DChoose && x.Kind() != ActChoose+CanonKind(sac) && payAsk(ln.opts[i]) {
			continue // the solver's own question, which payment (dirac/mana_solverask.go); "done" would answer gorge's next one, "up to two targets"
		}
		if dirac.DebugSolver && ln.proof == nil && d.Kind == DPriority && x.Kind() == ActChoose+CanonKind(tapcost) {
			continue // with a creature tapped for mana by hand, gorge taps the only others left and doesn't ask; the ends are compared
		}
		if c.pick != nil && x.Kind() == ActChoose+CanonKind(sac) && !slices.Contains(d.Options, x) {
			skipped = append(skipped, x)
			continue // what a source takes for its mana, asked at another place
		}
		if d.Kind != ln.kinds[i] || !slices.Contains(d.Options, x) {
			return 1 + i, botDiv("answer", fmt.Sprintf("answer %d, %v to %v, is not one of gorge's: %v %v", i, c.named([]Canon{x}), ln.kinds[i], d.Kind, c.named(d.Options)), nil, nil)
		}
		if ln.proof != nil && !equalActions(d.Options, ln.opts[i]) {
			return 1 + i, botDiv("choices", fmt.Sprintf("answer %d, %v, is chosen from %v, on dirac from %v", i, c.named([]Canon{x}), c.named(d.Options), c.named(ln.opts[i])), nil, nil)
		}
		c.Apply(x)
	}
	d := taken(c.Step(), 0)
	if done := Pack(ActDone, RefNone, RefNone, 0); c.manual != nil && d.Kind == DTarget && slices.Contains(d.Options, done) &&
		!slices.ContainsFunc(d.Options, func(x Canon) bool { return x != done && !ln.took(x) }) {
		// A creature the payment is about to sacrifice can still be chosen here (Pyretic Rebirth's "up to one"); the
		// kernel's line had no such target left to ask for.
		c.Apply(done)
		d = c.Step()
	}
	if ln.proof != nil { // the same sacrifices are chosen, if not in the same order
		for _, x := range skipped {
			j := slices.Index(took, x)
			if j < 0 {
				return 1 + len(ln.answers), botDiv("answer", fmt.Sprintf("gorge never asks for %v", c.named([]Canon{x})), nil, nil)
			}
			took = slices.Delete(took, j, j+1)
		}
		if len(took) > 0 {
			return 1 + len(ln.answers), botDiv("answer", fmt.Sprintf("the kernel never asks for %v", c.named(took)), nil, nil)
		}
	}
	if c.err != nil {
		return 1 + len(ln.answers), botDiv("error", c.err.Error(), nil, nil)
	}
	if d.Kind != DPriority && d.Kind != DNone {
		return 1 + len(ln.answers), botDiv("answer", fmt.Sprintf("gorge asks a further %v %v", d.Kind, actionStrings(d.Options)), nil, nil)
	}
	var pr Projection
	c.Project(&pr)
	pk := ln.end
	pr.Priority, pk.Priority = 0, 0
	if pr.Over && pk.Over && pr.Winner == pk.Winner || pr.equal(&pk) {
		if ln.proof != nil {
			ln.proof.side = c
		}
		return 0, nil
	}
	diff := DiffProjection(&pr, &pk)
	return 1000 - min(len(diff), 900), &Divergence{What: "botmenu", Field: "result " + firstField(diff), Diff: diff}
}

// tappedMenu taps the mana sources by hand on a clone of g, each with a random
// ability and colour, and checks that the bot menu has each play then offered.
// A source that costs more than its tap (a life, a sacrifice) or sets off a
// trigger is left untapped: a play that needs it is no plain omission. A play
// just undone twice is off both menus until something changes, which in gorge a
// tap is: it is no omission either.
func (b *botMenu) tappedMenu(g *GorgeSide, r *realSide, menu []Canon) *Divergence {
	c := g.probe()
	p := c.E.Pending().Player
	var before Projection
	g.probe().Project(&before)
	stack := len(c.E.G.Stack)
	tried := map[state.ObjID]bool{}
	var untap *GorgeSide // the position before the source being tapped
	taps := 0
	undo := func(why string) {
		b.st.skip("hand-tapped menu: a source left out, " + why)
		c, untap = untap, nil
	}
	done := false
	for range 400 {
		d := c.E.Pending()
		if untap != nil && (d == nil || c.E.G.Over || d.Player != p || d.Kind != decision.KPriority && (d.Kind != decision.KChoose || slices.ContainsFunc(d.Options, func(o decision.Option) bool { return o.Kind != "mana" }))) {
			undo("it ends the game or asks something else")
			continue
		}
		in := decision.Intent{Seq: d.Seq, Player: p}
		if d.Kind == decision.KPriority {
			if untap != nil {
				var after Projection
				c.probe().Project(&after)
				if len(c.E.G.Stack) != stack || after.Life != before.Life || moved(&before, &after) {
					undo("it costs more than its tap or has a trigger")
					continue
				}
				taps++
			}
			untap = nil
			var os []int
			for _, o := range d.Options {
				if o.Kind == "activate" && !tried[o.Obj] {
					os = append(os, o.Index)
				}
			}
			if len(os) == 0 {
				done = true
				break
			}
			o := optByIndex(d, os[b.intn(len(os))])
			tried[o.Obj] = true
			untap = c
			c = c.probe()
			in.Choices = []int{o.Index}
		} else {
			from := b.intn(len(d.Options))
			for j := range max(d.Min, 1) {
				in.Choices = append(in.Choices, d.Options[(from+j)%len(d.Options)].Index)
			}
		}
		if c.submit(in) != nil {
			undo("gorge refuses the tap")
		}
	}
	if !done {
		b.st.skip("hand-tapped menu: too many sources")
		return nil
	}
	if taps == 0 {
		return nil
	}
	d := c.Step()
	b.st.note(func() { b.st.Menus++ })
	for _, a := range d.Options {
		if slices.Contains(menu, a) {
			continue
		}
		if a.Src() != RefNone && r.s.HeldOut(dirac.Obj(a.Src())) {
			b.st.skip("hand-tapped menu: a play just undone twice")
			continue
		}
		if u := g.probe(); u.E.PoseUnpaid() {
			// with mana of every kind and nothing tapped, gorge must have the play too. Otherwise it wasn't mana it lacked: a
			// tap paid {E}, and only that let Izzet Generatorium draw. The menu before the tap is right to leave it out.
			if u.unpaid = true; !slices.Contains(u.Step().Options, a) {
				b.st.skip("hand-tapped menu: a play that a source's own cost made legal")
				continue
			}
		}
		if a.Kind() == ActCast && a.Mode()&15 == castModeOther { // emerge has no number of its own
			// Twisted Riddlekeeper's emerge with a Nyxborn Hydra bestowed on the last Eldrazi Spawn: sacrificing the Spawn for
			// mana before the cast makes the Hydra a creature to sacrifice. dirac offers that as one play (kw_emergefreed.go).
			// Reported here: the comparison below, with nothing tapped, has no such Hydra and would take the play for a cheaper one.
			if freed := attachedCreatures(c); len(freed) > 0 && !b.completes(c, a, freed) && b.completes(c, a, nil) {
				return botDiv("missing from the bot menu", fmt.Sprintf("%s sacrificing what a source's own cost made a creature, with pool %v (WUBRGC)", g.playName(a), c.E.G.Players[p].Pool), d.Options, menu)
			}
		}
		// The same mana with nothing tapped must offer the play too. Otherwise the taps made it cheaper: Luminous Rebuke
		// costs {3} less at a tapped creature, here only the player's own Llanowar Elves tapped for the {G}.
		if u := g.probe(); u.E.PoseManaOf(&c.E.G.Players[p]) {
			if u.unpaid = true; !slices.Contains(u.Step().Options, a) {
				b.st.skip("hand-tapped menu: a play that tapping its sources made cheaper")
				continue
			}
		}
		if !b.completes(c, a, nil) {
			b.st.skip("hand-tapped menu: gorge offers a play that no random answers completed")
			continue
		}
		return botDiv("missing from the bot menu", fmt.Sprintf("%s with pool %v (WUBRGC)", g.playName(a), c.E.G.Players[p].Pool), d.Options, menu)
	}
	return nil
}

// moved reports whether a card changed zones between a and b.
func moved(a, b *Projection) bool {
	if a.NInst != b.NInst {
		return true
	}
	for i := 0; i < int(a.NInst); i++ {
		if a.Cards[i].Zone != b.Cards[i].Zone {
			return true
		}
	}
	return false
}

// attachedCreatures lists what the player to act controls attached that is a
// creature card but no creature while attached (a bestowed Nyxborn Hydra).
func attachedCreatures(g *GorgeSide) (ids []state.ObjID) {
	for _, id := range g.E.G.Zone(state.ZBattlefield, g.E.Pending().Player) {
		if o := g.E.G.Obj(id); o != nil && o.AttachedTo != 0 && o.Face() != nil && o.Face().IsCreature() && !g.E.IsCreature(id) {
			ids = append(ids, id)
		}
	}
	return ids
}

// completes reports whether gorge's play a on c, answered at random, goes
// through with every permanent of keep still on the battlefield: it changes
// the position beyond the payer's pool and taps.
func (b *botMenu) completes(g *GorgeSide, a Canon, keep []state.ObjID) bool {
	for range 8 {
		c := g.probe()
		ok := func() (ok bool) {
			defer func() {
				if recover() != nil {
					ok = false
				}
			}()
			if d := c.Step(); !slices.Contains(d.Options, a) {
				return false
			}
			n := len(c.E.G.Stack)
			c.Apply(a)
			for range 80 {
				d := c.Step()
				if c.err != nil || d.Kind == DNone {
					return false
				}
				if d.Kind == DPriority {
					return len(c.E.G.Stack) > n && !slices.ContainsFunc(keep, func(id state.ObjID) bool {
						o := c.E.G.Obj(id)
						return o == nil || o.Zone != state.ZBattlefield
					})
				}
				c.Apply(d.Options[b.intn(len(d.Options))])
			}
			return false
		}()
		if ok {
			return true
		}
	}
	return false
}
