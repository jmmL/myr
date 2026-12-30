// Package offerfuzz looks for plays the kernel offers and cannot carry out.
//
// It needs no second engine. Games start from strange boards (InitNStart):
// random permanents, graveyard, exile, hand and life, from card mixes that
// cycle through a whole card list. At every decision every option is tried on a
// copy of the game, its follow-up questions answered at random. A play must not
// panic, must not stop the game at something the kernel does not model, must not
// be taken back, and a copy must pose the same question the game posed. It lives
// under dirac/oracle because it lowers its own card tables.
package offerfuzz

import (
	"fmt"
	"math/rand/v2"
	"regexp"
	"runtime/debug"
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kgen"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// Board is one starting position: enough, with the card list, to play it again.
type Board struct {
	Cards []string           `json:"cards"` // the names the table is lowered from
	Decks [2][]string        `json:"decks"`
	Seed  uint64             `json:"seed"`
	Cfg   string             `json:"cfg"`
	Seats [2]dirac.StartSeat `json:"start"`
}

// Step is one answer of the game, named so it can be found again.
type Step struct {
	Kind  uint8  `json:"k"`
	Src   string `json:"src,omitempty"`
	Tgt   string `json:"tgt,omitempty"`
	Mode  uint8  `json:"mode,omitempty"`
	Asked string `json:"asked,omitempty"` // what the question was, for a follow-up
}

// Fail is one thing found, with what it takes to see it again.
type Fail struct {
	Class  string `json:"class"` // panic, stall, undone, noop, reask, rule
	Sig    string `json:"sig"`
	Detail string `json:"detail"`
	Board  Board  `json:"board"`
	Path   []Step `json:"path"` // the game's answers up to the decision
	Try    []Step `json:"try"`  // the option tried there, then the follow-ups
	Count  int    `json:"count"`
	Name   string `json:"name,omitempty"` // the fault, on a saved repro
}

func config(name string) dirac.Config {
	var c dirac.Config
	switch name {
	case "all": // c1's settings
		c = dirac.PlayAllConfig()
		c.KeepHand = 1<<dirac.MaxSeats - 1
	case "person": // a person's seat in Battlesphere
		c = dirac.PlayAllConfig()
		c.KeepBest = 1<<dirac.MaxSeats - 1
		c.OpenDivide = 1<<dirac.MaxSeats - 1
	case "bare": // the zero Config: no surface of a real game, only some tools
	default:
		panic("unknown config " + name)
	}
	c.NoElide = true
	return c
}

// configs are the settings c1 and a person in Battlesphere play on.
var configs = []string{"all", "all", "person"}

// deck is a lowered card list.
type table struct {
	tb    *dirac.Table
	set   cardset.Set
	names []string
	types map[string]kop.TypeMask
	hurts map[string]bool // names whose mana can deal damage to their controller
	extra map[string]bool // creatures with a cost beyond the printed one
}

func lower(names []string, cardsDir string) (t *table, err error) {
	defer func() {
		if x := recover(); x != nil {
			err = fmt.Errorf("lowering panics: %v", x)
		}
	}()
	d, err := kgen.SynthUnionTable(names, cardsDir, "offerfuzz")
	if err != nil {
		return nil, err
	}
	co := scan(cardsDir)
	t = &table{set: cardset.Raw(cardset.NewDataSet(d)), types: map[string]kop.TypeMask{}, hurts: co.hurts, extra: co.extra}
	for _, n := range names {
		if i, ok := t.set.Lookup(n); ok && t.set.Supported()[i] {
			t.names = append(t.names, n)
		}
	}
	tb, ids, _, err := t.set.Matchup(entries(t.names), entries(basics))
	if err != nil {
		return nil, err
	}
	for i, n := range t.names {
		t.types[n] = tb.Cards[ids[i]].Types
	}
	return t, nil
}

type game struct {
	t    *table
	b    Board
	tb   *dirac.Table
	s    *dirac.State
	d    *dirac.Decision
	f    *dirac.State
	fd   *dirac.Decision
	pool *dirac.ForkPool
	path []Step
	// cantLose is set by broken for the position it looks at
	cantLose bool
	// blocks counts the blockers declared on each attacker in this combat
	blocks map[dirac.Obj]int
}

func entries(names []string) []cardset.Entry {
	var es []cardset.Entry
	at := map[string]int{}
	for _, n := range names {
		if i, ok := at[n]; ok {
			es[i].Count++
			continue
		}
		at[n] = len(es)
		es = append(es, cardset.Entry{Name: n, Count: 1})
	}
	return es
}

// start builds the game at its board. The decks in b are grouped by name, so a
// start's indices are into that order.
func (t *table) start(b Board) (g *game, err error) {
	var made *dirac.Table
	defer func() {
		if x := recover(); x != nil {
			dirac.ReleaseTable(made)
			panic(x)
		}
	}()
	ea, eb := entries(b.Decks[0]), entries(b.Decks[1])
	tb, x, y, err := t.set.Matchup(ea, eb)
	if err != nil {
		return nil, err
	}
	// Matchup lists copies by name; a start's indices are into the board's own order
	x, y = inOrder(b.Decks[0], ea, x), inOrder(b.Decks[1], eb, y)
	dirac.Register(tb)
	made = tb
	g = &game{t: t, b: b, tb: tb, s: new(dirac.State), d: new(dirac.Decision), f: new(dirac.State), fd: new(dirac.Decision), pool: dirac.NewForkPool()}
	var decks [dirac.MaxSeats][]dirac.CardID
	decks[0], decks[1] = x, y
	st := &dirac.Start{Seats: []dirac.StartSeat{b.Seats[0], b.Seats[1]}}
	g.s.InitNStart(tb, decks, 2, b.Seed, config(b.Cfg), st)
	return g, nil
}

func (g *game) name(s *dirac.State, c dirac.TCode) string {
	if !dirac.IsObjTarget(c) || int(c) >= s.NumObjs() {
		return fmt.Sprintf("@%d", c)
	}
	id := s.ObjCard(dirac.Obj(c))
	return fmt.Sprintf("%s#%d", g.tb.CardName(id), c)
}

func (g *game) step(s *dirac.State, a dirac.Action) Step {
	p := Step{Kind: uint8(a.Kind()), Mode: a.Mode()}
	switch a.Kind() {
	case dirac.AkPass, dirac.AkDone, dirac.AkKeep, dirac.AkMulligan:
	case dirac.AkTarget:
		p.Tgt = g.name(s, a.Target())
	case dirac.AkBlock:
		p.Src, p.Tgt = g.name(s, a.Source()), g.name(s, a.Target())
	case dirac.AkMode:
	default:
		p.Src = g.name(s, a.Source())
	}
	return p
}

var kindNames = []string{"pass", "land", "cast", "activate", "attack", "block", "done", "target", "mode", "choose", "keep", "mulligan", "order", "turn-up", "plot", "unlock", "casualty", "sneak", "bestow", "webslinging", "mayflash", "conspire", "mutate"}

func (p Step) String() string {
	k := "?"
	if int(p.Kind) < len(kindNames) {
		k = kindNames[p.Kind]
	}
	s := k
	if p.Src != "" {
		s += " " + p.Src
	}
	if p.Tgt != "" {
		s += " -> " + p.Tgt
	}
	if p.Mode != 0 {
		s += fmt.Sprintf(" [%d]", p.Mode)
	}
	return s
}

func match(d *dirac.Decision, g *game, s *dirac.State, p Step) (dirac.Action, bool) {
	// exact first, then by card name alone (object numbers move when a
	// shrunk board places fewer cards)
	for i := 0; i < int(d.N); i++ {
		q := p
		q.Asked = ""
		if g.step(s, d.Options[i]) == q {
			return d.Options[i], true
		}
	}
	bare := func(x Step) Step {
		x.Asked = ""
		x.Src, _, _ = strings.Cut(x.Src, "#")
		x.Tgt, _, _ = strings.Cut(x.Tgt, "#")
		return x
	}
	want := bare(p)
	for i := 0; i < int(d.N); i++ {
		if bare(g.step(s, d.Options[i])) == want {
			return d.Options[i], true
		}
	}
	return 0, false
}

// snap is everything a play can change that a player could see.
type snap struct {
	life  [2]int
	pool  [2][2][kop.NumManaKinds]uint8
	stack int
	objs  []byte
}

func take(s *dirac.State) snap {
	var x snap
	for p := 0; p < 2; p++ {
		x.life[p] = s.LifeOf(uint8(p))
		x.pool[p][0], x.pool[p][1] = s.PoolOf(uint8(p))
	}
	x.stack = s.StackLen()
	for i := 0; i < s.NumObjs(); i++ {
		o := dirac.Obj(i)
		b := byte(s.ObjZone(o))
		if s.Tapped(o) {
			b |= 0x80
		}
		x.objs = append(x.objs, b, byte(min(s.Damage(o), 255)))
		n := 0
		for k := range 8 {
			n = n*7 + s.Counters(o, kop.CounterKind(k))
		}
		x.objs = append(x.objs, byte(n), byte(n>>8))
	}
	return x
}

func (x snap) same(y snap) bool {
	return x.life == y.life && x.pool == y.pool && x.stack == y.stack && slices.Equal(x.objs, y.objs)
}

var digits = regexp.MustCompile(`[0-9]+`)

// frames are the kernel functions a panic came through, innermost first.
func frames(stack []byte) string {
	var out []string
	seen := false
	for _, l := range strings.Split(string(stack), "\n") {
		if strings.HasPrefix(l, "panic(") {
			seen = true
			continue
		}
		if !seen || !strings.HasPrefix(l, "github.com/adams-shaun/gorge/dirac") || strings.Contains(l, "/oracle/offerfuzz.") {
			continue
		}
		if i := strings.LastIndex(l, "("); i > 0 {
			l = l[:i]
		}
		l = strings.TrimPrefix(l, "github.com/adams-shaun/gorge/")
		out = append(out, l)
		if len(out) == 3 {
			break
		}
	}
	return strings.Join(out, " < ")
}

func panicFail(x any, stack []byte) (string, string) {
	msg := fmt.Sprint(x)
	return digits.ReplaceAllString(msg, "N") + " | " + frames(stack), msg + "\n" + string(stack)
}

func isPlay(k dirac.ActionKind) bool {
	switch k {
	case dirac.AkPlayLand, dirac.AkCast, dirac.AkActivate, dirac.AkCastCasualty, dirac.AkPlot, dirac.AkSneak, dirac.AkBestow, dirac.AkWebSling, dirac.AkMayFlash, dirac.AkCastConspire, dirac.AkMutate, dirac.AkTurnFaceUp, dirac.AkUnlock:
		return true
	}
	return false
}

// asks names a follow-up question.
func asks(d *dirac.Decision) string {
	switch d.Kind {
	case dirac.DkTarget:
		return "target"
	case dirac.DkModes:
		return "modes"
	case dirac.DkTriggerOrder:
		return "order"
	}
	names := map[dirac.ChoiceKind]string{dirac.ChX: "x", dirac.ChCostDiscard: "cost-discard", dirac.ChCostSacrifice: "cost-sacrifice", dirac.ChCostTap: "cost-tap", dirac.ChAltAdd: "additional-cost", dirac.ChLegend: "legend-rule", dirac.ChWardPay: "ward", dirac.ChOptional: "may", dirac.ChGenPip: "mana-or-life", dirac.ChGenConvoke: "convoke-improvise"}
	if n := names[d.Sub]; n != "" {
		return n
	}
	return fmt.Sprintf("choice-%d", d.Sub)
}

// askedSet is the kinds of question a line answered, for a signature.
func askedSet(did []Step) string {
	var k []string
	for _, p := range did[1:] {
		if !slices.Contains(k, p.Asked) {
			k = append(k, p.Asked)
		}
	}
	slices.Sort(k)
	if len(k) == 0 {
		return "nothing asked"
	}
	return "asked " + strings.Join(k, ",")
}

func followUp(k dirac.DecisionKind) bool {
	return k == dirac.DkTarget || k == dirac.DkModes || k == dirac.DkChoose || k == dirac.DkTriggerOrder
}

// try plays option a on a copy of the game, its follow-up questions answered by
// pick, until the next priority or combat declaration. It returns what went
// wrong ("" nothing) and the answers given.
func (g *game) try(a dirac.Action, pick func(s *dirac.State, d *dirac.Decision) (dirac.Action, bool)) (class, sig, detail string, did []Step, finished bool) {
	did = []Step{g.step(g.s, a)}
	defer func() {
		if x := recover(); x != nil {
			class, finished = "panic", true
			sig, detail = panicFail(x, debug.Stack())
		}
	}()
	f, d := g.f, g.fd
	f.CopyFrom(g.s)
	f.UseForkPool(g.pool)
	player := g.d.Player
	asked := g.d.Kind
	src := a.Source()
	play := asked == dirac.DkPriority && isPlay(a.Kind())
	var before snap
	var zone kop.Zone
	if play {
		before = take(f)
		if dirac.IsObjTarget(src) {
			zone = f.ObjZone(dirac.Obj(src))
		}
	}
	f.Apply(a)
	for n := 0; ; n++ {
		f.StepInto(d)
		if x := f.StallReason(); x != 0 && dirac.StallIsUnmodelled(x) {
			return "stall", "stall " + dirac.StallName(x) + " after " + bareSig(did[0]), dirac.StallName(x), did, true
		}
		if !followUp(d.Kind) {
			break
		}
		if d.N == 0 {
			return "panic", "a question with no options after " + bareSig(did[0]), "no options", did, true
		}
		if n == 80 {
			return "stall", "80 questions and no priority after " + bareSig(did[0]), "loop", did, true
		}
		b, ok := pick(f, d)
		if !ok {
			return "", "", "", did, false
		}
		st := g.step(f, b)
		st.Asked = asks(d)
		did = append(did, st)
		f.Apply(b)
	}
	if play && f.LifeOf(player) < 0 && before.life[player] > 0 {
		lost := before.life[player] - f.LifeOf(player)
		if pain := g.hurt(f, player); lost > pain {
			// with damaging mana among the payment, the cost was checked against
			// the life held before that damage
			how := "life below zero from "
			if pain > 0 {
				how = "life cost paid after painful mana by "
			}
			return "rule", how + bareSig(did[0]), fmt.Sprintf("p%d went from %d to %d life paying (CR 119.4)", player, before.life[player], f.LifeOf(player)), did, true
		}
	}
	if d.Kind == dirac.DkPriority {
		if why := g.broken(f); why != "" {
			return "broken", "broken: " + ruleSig(why) + " after " + bareSig(did[0]), why, did, true
		}
	}
	if !play || d.Kind == dirac.DkNone {
		return "", "", "", did, true
	}
	if a.Kind() != dirac.AkActivate && a.Kind() != dirac.AkTurnFaceUp && a.Kind() != dirac.AkUnlock && dirac.IsObjTarget(src) {
		cast := a.Kind() != dirac.AkPlayLand && a.Kind() != dirac.AkPlot
		stayed := f.ObjZone(dirac.Obj(src)) == zone && !onStack(f, dirac.Obj(src))
		if !cast {
			stayed = stayed && f.StackLen() == int(before.stack)
		}
		if stayed && !strings.Contains(askedSet(did), "legend-rule") {
			return "undone", "undone " + bareSig(did[0]) + " (" + askedSet(did) + ")", "the card is still where it was and nothing is on the stack", did, true
		}
	} else if take(f).same(before) {
		return "noop", "noop " + bareSig(did[0]) + " (" + askedSet(did) + ")", "nothing changed", did, true
	}
	return "", "", "", did, true
}

func bareSig(p Step) string {
	p.Src, _, _ = strings.Cut(p.Src, "#")
	p.Tgt = ""
	return p.String()
}

// hurt is how much of p's life loss damaging mana sources can account for: one
// for each that the play tapped or used up.
func (g *game) hurt(f *dirac.State, p uint8) (n int) {
	for i := 0; i < g.s.NumObjs(); i++ {
		o := dirac.Obj(i)
		if g.s.ObjZone(o) != kop.ZoneBattlefield || g.s.Controller(o) != p {
			continue
		}
		front, _, _ := strings.Cut(g.tb.CardName(g.s.ObjCard(o)), " // ")
		if g.t.hurts[front] && (f.ObjZone(o) != kop.ZoneBattlefield || f.Tapped(o) && !g.s.Tapped(o)) {
			n++
		}
	}
	return n
}

// onStack says whether card o is a spell on the stack.
func onStack(s *dirac.State, o dirac.Obj) bool {
	for i := range s.StackLen() {
		if _, src, _, _ := s.StackEntry(i); src == o {
			return true
		}
	}
	return false
}

// reask poses the game's question again on a copy, as the search does.
func (g *game) reask() (class, sig, detail string) {
	defer func() {
		if x := recover(); x != nil {
			class = "panic"
			sig, detail = panicFail(x, debug.Stack())
			sig = "asked again: " + sig
		}
	}()
	g.f.CopyFrom(g.s)
	g.f.UseForkPool(g.pool)
	g.f.StepInto(g.fd)
	a, b := g.d, g.fd
	if a.Kind != b.Kind || a.Player != b.Player || a.Sub != b.Sub || !slices.Equal(a.Options[:a.N], b.Options[:b.N]) {
		return "reask", fmt.Sprintf("reask kind %d sub %d", a.Kind, a.Sub), fmt.Sprintf("the game asks %d options, a copy asked again %d", a.N, b.N)
	}
	return "", "", ""
}

func random(r *rand.Rand) func(*dirac.State, *dirac.Decision) (dirac.Action, bool) {
	return func(_ *dirac.State, d *dirac.Decision) (dirac.Action, bool) {
		if d.N == 0 {
			return 0, false
		}
		return d.Options[r.IntN(int(d.N))], true
	}
}

// choose is the game's own policy: it rarely passes when it can act.
func choose(r *rand.Rand, d *dirac.Decision) dirac.Action {
	for {
		a := d.Options[r.IntN(int(d.N))]
		if d.N > 1 && d.Kind == dirac.DkPriority && a.Kind() == dirac.AkPass && r.IntN(4) != 0 {
			continue
		}
		return a
	}
}

func inOrder(deck []string, es []cardset.Entry, ids []dirac.CardID) []dirac.CardID {
	of := map[string]dirac.CardID{}
	i := 0
	for _, e := range es {
		of[e.Name] = ids[i]
		i += e.Count
	}
	out := make([]dirac.CardID, len(deck))
	for j, n := range deck {
		out[j] = of[n]
	}
	return out
}

var objRef = regexp.MustCompile(`^[^:]*: `)

// ruleSig is a broken rule without the object it names.
func ruleSig(why string) string { return objRef.ReplaceAllString(why, "") }
