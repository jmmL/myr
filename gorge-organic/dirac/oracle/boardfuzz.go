package oracle

import (
	"cmp"
	"fmt"
	"io"
	"maps"
	"math/rand/v2"
	"regexp"
	"runtime/debug"
	"slices"
	"strings"
	"time"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/rules"
	"github.com/adams-shaun/gorge/engine/state"
)

// Small random boards (cmd/boardfuzz). A whole game rarely reaches an odd payment: a
// Spawn sacrificed for an alternative cost at 2 life beside a card that grants mana. A
// board is dealt at one: few lands, awkward sources, permanents that change costs or
// grant permissions, and in hand the cards that ask for them. Both engines play a few
// decisions from it in lockstep, with the bots' menu, every play's payment and the
// position it leads to compared with gorge (BotMenuCheck, dense).
//
// The cards are sorted by what their scripts say, so another set needs only its list.

// FuzzBoard is one position and all it takes to play it again.
type FuzzBoard struct {
	Scenario *Scenario `json:"scenario"`
	Energy   [2]int32  `json:"energy,omitempty"`
	// Maker is a card in p0's hand that is cast first, with exactly its mana floating
	// (Float), because a start can't place the token it makes.
	Maker string `json:"maker,omitempty"`
	Float string `json:"float,omitempty"`
	// Rest: the board begins on p0's second turn, so that the token can attack and tap.
	Rest bool `json:"rest,omitempty"`
	// Decisions played from it; 0: BoardRun.MaxDecisions.
	Decisions int    `json:"decisions,omitempty"`
	Seed      uint64 `json:"seed"`
}

// BoardCards is a card list sorted by what makes a board awkward.
type BoardCards struct {
	All     []string
	Lands   []string // lands other than the basics
	Sources []string // permanents, lands included, whose mana costs more than a tap, or that grant or change mana
	Changes []string // permanents that change costs or grant permissions
	Reacts  []string // the other permanents that react to a sacrifice, a tap, a cast or lost life
	Costly  []string // cards with another cost, an added cost, {X} or Phyrexian mana
	Bodies  []string // plain creatures
	Makers  []string // cards that make a token which can be sacrificed for mana
	reg     *cards.Registry
	hot     []string // the lands of Sources
	// Aim: when set, every board has one or two of these cards; with AimAll, every one of them.
	Aim     []string        `json:"-"`
	AimAll  bool            `json:"-"`
	noStart map[string]bool // cards a start can't place on the battlefield
	theme   map[string]uint // the boardThemes of a card, a bit each
}

// boardThemes are what cards that meet in one payment have in common, by their printed text. Half of the boards keep to
// one of the focus's, so that a fault that takes three particular cards comes up more often.
var boardThemes = []*regexp.Regexp{
	regexp.MustCompile(`\{E\}`),
	regexp.MustCompile(`(?i)(sacrifice|dies)`),
	regexp.MustCompile(`(?i)(\{C\}|colorless|eldrazi|devoid)`),
	regexp.MustCompile(`(?i)(artifact|improvise|affinity|treasure)`),
	regexp.MustCompile(`(?i)(graveyard|flashback|retrace|escape|unearth)`),
	regexp.MustCompile(`(?i)(pay \w+ life|/P\}|damage to you|you lose \w+ life|you gain \w+ life)`),
	regexp.MustCompile(`(?i)(convoke|tap \w+ untapped|: add [^.]*(any color|\{\w\}\{\w\})|spend mana)`),
	regexp.MustCompile(`(?i)(emerge|evoke|kicker|bestow|without paying|rather than pay|costs? \{?\w+\}? (more|less))`),
}

var (
	basicLands  = []string{"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"}
	costKeyword = regexp.MustCompile(`(?i)^(convoke|improvise|emerge|bestow|evoke|kicker|multikicker|overload|escape|flashback|affinity|delve|retrace|madness|foretell|prototype|cycling|typecycling|landcycling|plot|suspend|buyback|replicate|dash|spectacle|surge|casualty|bargain|offspring|gift|disguise|morph|megamorph|encore|unearth|embalm|eternalize|warp|blitz|impending|entwine|escalate|splice|awaken|alternateadditionalcost|harmonize)\b`)
	costStatic  = regexp.MustCompile(`(?i)(reducecost|raisecost|setcost|alternativecost|maypay|mayplay|manaconvert|unspentmana|cantbecast|castwithflash|optionalcost)`)
	costGrant   = regexp.MustCompile(`(?i)(convoke|improvise|emerge|retrace|flashback|escape|madness|evoke|cascade|affinity|mayplay|ab\$ ?mana|manaconvert|cycling)`)
	payTrigger  = regexp.MustCompile(`(?i)^(sacrificed.*|tapsformana|taps|manaadded|spellcast.*|lifelost.*|changeszone.*|counteradded.*|discarded.*)$`)
	manaToken   = regexp.MustCompile(`(?i)(spawn_sac|scion_sac|treasure_sac)`)
	costlyCost  = regexp.MustCompile(`(Sac<|PayLife|SubCounter|PayEnergy|tapXType|Discard<|ExileFrom|X)`)
)

func faceText(f *cards.Face) string {
	var b strings.Builder
	for _, k := range scenarioSortedKeys(f.SVars) {
		b.WriteString(f.SVars[k])
		b.WriteByte('\n')
	}
	for _, a := range f.Abilities {
		b.WriteString(a.Line)
		b.WriteByte('\n')
		b.WriteString(saBlob(f, a))
	}
	for i := range f.Triggers {
		b.WriteString(saBlob(f, &cards.SA{Params: f.Triggers[i].Params}))
	}
	return b.String()
}

// SortBoardCards sorts names. A name the corpus lacks is an error.
func SortBoardCards(reg *cards.Registry, names []string) (*BoardCards, error) {
	bc := &BoardCards{reg: reg, noStart: map[string]bool{}, theme: map[string]uint{}}
	for _, n := range names {
		c, ok := reg.Lookup(n)
		if !ok {
			if c, ok = reg.Lookup(strings.TrimSpace(strings.SplitN(n, "//", 2)[0])); !ok {
				return nil, fmt.Errorf("no card named %q", n)
			}
		}
		n = c.Faces[0].Name
		if slices.Contains(bc.All, n) || slices.Contains(basicLands, n) {
			continue
		}
		bc.All = append(bc.All, n)
		if rules.ETBChoiceAsks(c) || !permanentFace(c.Faces[0]) {
			bc.noStart[n] = true
		}
		var source, change, react, costly, maker bool
		for _, f := range c.Faces {
			if f == nil {
				continue
			}
			text := faceText(f)
			for t, re := range boardThemes {
				if re.MatchString(f.Oracle) {
					bc.theme[n] |= 1 << t
				}
			}
			maker = maker || manaToken.MatchString(text) && f == c.Faces[0]
			costly = costly || strings.ContainsAny(f.ManaCost, "XP")
			for _, k := range f.Keywords {
				costly = costly || costKeyword.MatchString(k)
			}
			for _, a := range f.Abilities {
				cost := a.Params["Cost"]
				if strings.HasPrefix(a.API, "Mana") {
					source = source || a.Sub != nil || cost != "T" || !f.IsLand()
				} else if a.Kind == "SP" || a.Kind == "AB" {
					costly = costly || costlyCost.MatchString(cost)
				}
			}
			for i := range f.Statics {
				st := &f.Statics[i]
				var ps strings.Builder
				for _, k := range scenarioSortedKeys(st.Params) {
					ps.WriteString(k + "$ " + st.Params[k] + "\n")
				}
				switch {
				case costStatic.MatchString(st.Mode + "\n" + ps.String()):
					change = true
					costly = costly || !permanentFace(f) || strings.Contains(ps.String(), "Card.Self")
				case costGrant.MatchString(ps.String() + text):
					change = true
				}
			}
			for i := range f.Triggers {
				react = react || payTrigger.MatchString(f.Triggers[i].Mode) && !strings.Contains(f.Triggers[i].Params["ValidCard"], "Card.Self")
			}
			change = change || strings.Contains(text, "MayPlay")
		}
		f := c.Faces[0]
		if f.IsLand() {
			bc.Lands = append(bc.Lands, n)
		}
		if permanentFace(f) && source {
			bc.Sources = append(bc.Sources, n)
		}
		if permanentFace(f) && change {
			bc.Changes = append(bc.Changes, n)
		}
		if permanentFace(f) && react && !change {
			bc.Reacts = append(bc.Reacts, n)
		}
		if costly {
			bc.Costly = append(bc.Costly, n)
		}
		if maker {
			bc.Makers = append(bc.Makers, n)
		}
		if f.IsCreature() && !bc.noStart[n] {
			bc.Bodies = append(bc.Bodies, n)
		}
	}
	for _, n := range bc.Lands {
		if slices.Contains(bc.Sources, n) {
			bc.hot = append(bc.hot, n)
		}
	}
	if len(bc.All) == 0 {
		return nil, fmt.Errorf("no cards")
	}
	return bc, nil
}

// SortAim learns of the cards of Aim that aren't in the list what a start needs to know.
func (bc *BoardCards) SortAim() error {
	if len(bc.Aim) == 0 {
		return nil
	}
	of, err := SortBoardCards(bc.reg, bc.Aim)
	if err != nil {
		return err
	}
	maps.Copy(bc.noStart, of.noStart)
	return nil
}

func enchantsCreature(k string) bool {
	return strings.HasPrefix(k, "Enchant:Creature") || strings.HasPrefix(k, "Enchant:Permanent") || k == "Enchant creature" || k == "Enchant permanent"
}

func permanentFace(f *cards.Face) bool {
	return !slices.ContainsFunc(f.Types, func(t string) bool { return t == "Instant" || t == "Sorcery" })
}

// Deal deals board i of the run with that seed. Card i of a shuffled walk through the
// list is its focus, so every card comes up equally often as a card to play.
func (bc *BoardCards) Deal(seed uint64, i int) *FuzzBoard {
	n := len(bc.All)
	walk := rand.New(rand.NewPCG(seed, uint64(i/n)<<1|1)).Perm(n)
	focus := bc.All[walk[i%n]]
	r := rand.New(rand.NewPCG(seed, uint64(i)<<1))
	var theme uint // 0: none
	if t := bc.theme[focus]; t != 0 && r.IntN(2) == 0 {
		for theme == 0 {
			theme = t & (1 << r.IntN(len(boardThemes)))
		}
	}
	pick := func(from []string) string {
		n := from[r.IntN(len(from))]
		for tries := 0; theme != 0 && bc.theme[n]&theme == 0 && tries < 4; tries++ {
			n = from[r.IntN(len(from))]
		}
		return n
	}
	life := func(of ...int32) *int32 { l := of[r.IntN(len(of))]; return &l }
	var me, op ScenarioSeat
	field := func(s *ScenarioSeat, name string) {
		if slices.Contains(s.Battlefield, name) && !slices.Contains(basicLands, name) && r.IntN(4) > 0 {
			return // a draft deck seldom has a second copy
		}
		bc.place(s, name)
	}
	some := func(from []string) string {
		if len(from) == 0 {
			return ""
		}
		return pick(from)
	}
	me.Hand = []string{focus}
	// A third of the boards are thin: a spell's only target or the only source of a colour is one permanent there, and
	// a play that has to spend it is where many payment faults were.
	thin := r.IntN(3) == 0
	atMost := func(n, few int) int { // 0 to n-1, or to few-1 on a thin board
		if thin {
			n = few
		}
		return r.IntN(n)
	}
	for range 1 + atMost(4, 2) {
		if len(bc.Costly) > 0 && r.IntN(3) > 0 {
			me.Hand = append(me.Hand, pick(bc.Costly))
		} else {
			me.Hand = append(me.Hand, pick(bc.All))
		}
	}
	// The lands: mostly of the hand's colours, few kinds, so that a colour has one or two sources.
	var mask uint8
	for _, h := range me.Hand {
		if c, ok := bc.reg.Lookup(h); ok {
			mask |= c.ColourIdentity()
		}
	}
	mine := basicsFor(mask)
	for range 1 + atMost(7, 3) {
		switch k := r.IntN(10); {
		case k < 4:
			field(&me, pick(mine))
		case k < 5:
			field(&me, pick(basicLands))
		case k < 8:
			field(&me, some(bc.hot))
		default:
			field(&me, some(bc.Lands))
		}
	}
	for range atMost(3, 2) {
		field(&me, some(bc.Sources))
	}
	for range 1 + atMost(2, 1) {
		field(&me, some(bc.Changes))
	}
	if !thin && r.IntN(2) == 0 {
		field(&me, some(bc.Reacts))
	}
	for range atMost(3, 2) {
		field(&me, some(bc.Bodies))
	}
	for range r.IntN(4) {
		me.Graveyard = append(me.Graveyard, pick(bc.All))
	}
	switch r.IntN(8) {
	case 0: // the focus is in the graveyard or in play instead of in hand
		me.Hand, me.Graveyard = me.Hand[1:], append(me.Graveyard, focus)
	case 1:
		if !bc.noStart[focus] {
			me.Hand = me.Hand[1:]
			field(&me, focus)
		}
	}
	if len(bc.Aim) > 0 {
		aim := bc.Aim
		if !bc.AimAll {
			aim = []string{pick(bc.Aim), pick(bc.Aim)}[:1+r.IntN(2)]
		}
		for _, n := range aim {
			if bc.noStart[n] || r.IntN(2) == 0 && !slices.Contains(bc.Lands, n) {
				me.Hand = append(me.Hand, n)
			} else {
				field(&me, n)
			}
		}
	}
	me.Life = life(1, 2, 3, 4, 6, 20, 20, 20)
	for range atMost(3, 2) {
		field(&op, some(bc.Bodies))
	}
	for range r.IntN(3) {
		field(&op, pick(basicLands))
	}
	if r.IntN(4) == 0 {
		field(&op, some(bc.Changes))
	}
	if r.IntN(3) == 0 {
		op.Hand = append(op.Hand, pick(bc.All))
	}
	for range r.IntN(2) {
		op.Graveyard = append(op.Graveyard, pick(bc.All))
	}
	op.Life = life(2, 5, 20, 20)
	maker := ""
	if len(bc.Makers) > 0 && r.IntN(2) == 0 {
		maker = pick(bc.Makers)
		me.Hand = append(me.Hand, maker)
	}
	return bc.finish(r, focus, me, op, maker, true)
}

// place puts a card on s's battlefield, an Aura on a creature there; not one a start can't place.
func (bc *BoardCards) place(s *ScenarioSeat, name string) {
	if name == "" || bc.noStart[name] {
		return
	}
	if c, _ := bc.reg.Lookup(name); slices.Contains(c.Faces[0].Types, "Aura") { // it needs something to enchant
		for _, host := range s.Battlefield {
			if h, _ := bc.reg.Lookup(host); h.Faces[0].IsCreature() && slices.ContainsFunc(c.Faces[0].Keywords, enchantsCreature) {
				s.Attached = append(s.Attached, ScenarioAttach{Card: name, To: host})
				return
			}
		}
		return
	}
	s.Battlefield = append(s.Battlefield, name)
}

// finish adds what the dealt cards don't say: counters, tapped permanents, energy, and which card in p0's hand makes a token first.
func (bc *BoardCards) finish(r *rand.Rand, focus string, me, op ScenarioSeat, maker string, energy bool) *FuzzBoard {
	for _, s := range []*ScenarioSeat{&me, &op} {
		for _, name := range s.Battlefield {
			c, _ := bc.reg.Lookup(name)
			if c.Faces[0].IsCreature() && r.IntN(8) == 0 {
				if s.Counters == nil {
					s.Counters = map[string]map[string]int32{}
				}
				s.Counters[name] = map[string]int32{"P1P1": 1 + int32(r.IntN(2))}
			}
		}
		if len(s.Battlefield) > 0 && r.IntN(8) == 0 {
			s.Tapped = append(s.Tapped, s.Battlefield[r.IntN(len(s.Battlefield))])
		}
	}
	b := &FuzzBoard{Seed: r.Uint64() >> 1}
	if maker != "" {
		c, _ := bc.reg.Lookup(maker)
		b.Maker, b.Float = maker, floatFor(c.Faces[0].ManaCost)
		b.Rest = r.IntN(2) == 0
	}
	if energy && r.IntN(2) == 0 {
		b.Energy[0] = int32(1 + r.IntN(6))
	}
	b.Scenario = &Scenario{Format: scenarioFormat, Focus: focus, Players: 2, Game: "constructed", Turn: 1, Phase: "main1",
		MaxTurns: 6, Filler: "basics", Opponent: "passive", Seats: map[string]ScenarioSeat{"p0": me, "p1": op}}
	return b
}

// DealDeck deals board i of the run from two of these real decks, every card at most as often as its deck has it. How often a
// fault shows on such boards says how often draft decks can meet it; low life and a card on the battlefield are still much more
// common than in a game.
func (bc *BoardCards) DealDeck(seed uint64, i int, decks [][]string) *FuzzBoard {
	r := rand.New(rand.NewPCG(seed, uint64(i)<<1|1))
	split := func() (lands, spells []string) {
		d := decks[r.IntN(len(decks))]
		for _, j := range r.Perm(len(d)) {
			if c, ok := bc.reg.Lookup(d[j]); ok && c.Faces[0].IsLand() {
				lands = append(lands, d[j])
			} else if ok {
				spells = append(spells, d[j])
			}
		}
		return lands, spells
	}
	take := func(from *[]string, n int) []string {
		n = min(n, len(*from))
		out := (*from)[:n:n]
		*from = (*from)[n:]
		return out
	}
	life := func(of ...int32) *int32 { l := of[r.IntN(len(of))]; return &l }
	var me, op ScenarioSeat
	lands, spells := split()
	energy := slices.ContainsFunc(spells, func(n string) bool { return bc.theme[n]&1 != 0 })
	me.Hand = append(take(&spells, 2+r.IntN(3)), take(&lands, r.IntN(2))...)
	focus, maker := "", ""
	for _, n := range me.Hand {
		if focus == "" {
			focus = n
		}
		if slices.Contains(bc.Makers, n) && r.IntN(2) == 0 {
			maker = n
		}
	}
	for _, n := range append(take(&lands, 2+r.IntN(6)), take(&spells, 1+r.IntN(5))...) {
		bc.place(&me, n)
	}
	me.Graveyard = take(&spells, r.IntN(5))
	me.Life = life(1, 2, 3, 5, 8, 12, 20, 20)
	lands, spells = split()
	for _, n := range append(take(&lands, r.IntN(4)), take(&spells, r.IntN(4))...) {
		bc.place(&op, n)
	}
	op.Hand, op.Graveyard = take(&spells, r.IntN(2)), take(&spells, r.IntN(2))
	op.Life = life(2, 5, 12, 20)
	return bc.finish(r, focus, me, op, maker, energy)
}

// floatFor is mana that pays a printed cost, X as 1: a letter each, as an oracle stand-in has them.
func floatFor(cost string) string {
	var b strings.Builder
	for _, s := range strings.Fields(cost) {
		var n int
		if _, err := fmt.Sscanf(s, "%d", &n); err == nil && !strings.ContainsAny(s, "WUBRG") {
			b.WriteString(strings.Repeat("C", n))
			continue
		}
		if i := strings.IndexAny(s, "WUBRGCX"); i >= 0 {
			b.WriteString(strings.Replace(s[i:i+1], "X", "C", 1))
		}
	}
	return b.String()
}

// BoardOutcome is what one board showed.
type BoardOutcome struct {
	Verdict   string      // "agree", "fault", "stopped" (a declared limit), "unmodelled", "refused", "not dealt"
	Sig       string      // what kind of fault, and the play: equal for equal causes, more or less
	Why       string      // the reason of any other verdict
	Div       *Divergence `json:",omitempty"`
	Actions   []string    `json:",omitempty"` // as card names
	Where     string      `json:",omitempty"` // the moment of the fault, and what the bots' menu says there
	Decisions int
	Accepted  int // legal payments that differ (RunConfig.AcceptPayments)
}

// BoardRun is what the boards of a run share.
type BoardRun struct {
	Corpus *Corpus
	Table  BridgeTable // the set that holds every card of the list
	Stats  BotMenuStats
	Steps  StepStats
	// MaxDecisions a board; 0: 8.
	MaxDecisions int
	// Trace, when set, gets the menus of both engines and of the bots at every decision.
	Trace io.Writer
	look  func(*GorgeSide, *realSide) // a test's own look at every decision
}

// Play plays one board in lockstep.
func (br *BoardRun) Play(b *FuzzBoard) (o BoardOutcome) {
	defer func() {
		if x := recover(); x != nil {
			o = BoardOutcome{Verdict: "fault", Sig: "panic outside the game", Why: fmt.Sprintf("%v\n%s", x, debug.Stack())}
		}
	}()
	m, err := br.Corpus.ScenarioMatchup(b.Scenario, 0)
	if err != nil {
		return BoardOutcome{Verdict: "not dealt", Why: err.Error()}
	}
	for p, n := range b.Energy {
		if n > 0 {
			m.Start.Seats[p].PlayerCounters = []rules.StartPlayerCounter{{Kind: "ENERGY", N: n}}
		}
	}
	var names []string
	for p := range 2 {
		for _, cd := range m.SeatDeck(p) {
			names = append(names, cd.Faces[0].Name)
		}
	}
	set, err := br.Table(names)
	if err != nil {
		return BoardOutcome{Verdict: "not dealt", Why: err.Error()}
	}
	tbl, err := bridgeTable(set, br.Corpus.Reg, m)
	if err != nil {
		return BoardOutcome{Verdict: "refused", Why: err.Error()}
	}
	seed := rules.SeedForStarter(b.Seed, 2, 0)
	rc := RunConfig{MaxTurns: int32(b.Scenario.MaxTurns), AcceptPayments: true}
	limit, asked := cmp.Or(b.Decisions, br.MaxDecisions, 8), 0
	rc.MaxDecisions = limit + 200 // what comes before the board begins; the check ends the board in time
	bm := newBotMenu(seed, &br.Stats)
	bm.dense = true
	steps, cast := &stepCheck{st: &br.Steps, fork: 3, n: int(b.Seed % 3)}, b.Maker == ""
	rc, pol := steps.arm(rc, boardPolicy(b, &cast), seed)
	rc = bm.arm(rc)
	check, begun := rc.Check, false
	rc.Check = func(g *GorgeSide, k Side) *Divergence {
		if begun = begun || b.ready(g); !begun {
			return nil // the maker's mana isn't floating yet, or its token hasn't rested
		}
		if asked >= limit {
			return &Divergence{What: boardDone}
		}
		asked++
		if br.Trace != nil {
			traceMenus(br.Trace, g, k)
		}
		if r, ok := k.(*realSide); ok && br.look != nil {
			br.look(g, r)
		}
		return check(g, k)
	}
	g, err := NewGorgeSide(m, seed, rc.Config, nil)
	if err != nil {
		return BoardOutcome{Verdict: "not dealt", Why: err.Error()}
	}
	k, err := SetSide(set, tbl, rc.Config)(m, seed)
	if err != nil {
		return BoardOutcome{Verdict: "not dealt", Why: err.Error()}
	}
	defer CloseSide(k)
	var rp *bridgeReplay
	if b.Float != "" {
		rp = &bridgeReplay{si: []rules.OracleStandIn{{Seat: 0, Mana: b.Float}}}
		g.PreStep = func(g *GorgeSide) {
			if rp.next == 0 && atMain(g) {
				rp.next = 1
				if err := g.E.ApplyOracleStandIn(rp.si[0]); err != nil {
					rp.err = err.Error()
					return
				}
				rp.kq = append(rp.kq, rp.si[0])
				g.fr, g.dirty = nil, true
			}
		}
		SetPreDecide(k, rp.kernelPre)
	}
	res := LockstepLed(m, seed, g, k, pol, rc)
	o = BoardOutcome{Verdict: "agree", Decisions: res.Decisions, Accepted: len(res.Accepted)}
	fault := func(sig string) {
		o.Verdict, o.Div, o.Sig = "fault", res.Div, sig
		o.Actions = g.named(res.Actions)
	}
	switch {
	case res.Div != nil && res.Div.What == boardDone:
	case res.Div != nil && res.Div.At == 0 && (res.Div.What == "projection" || res.Div.What == "decision"):
		// mostly a start that one engine sets up differently; saved to be read, and no fault
		fault("the starts differ: " + boardSig(res.Div, m))
		o.Verdict, o.Why = "not dealt", "the two starts differ"
	case res.Div != nil:
		fault(boardSig(res.Div, m))
		o.Where = whereAt(g, k, res.Div)
	case res.StallUnmodelled:
		o.Verdict, o.Why, o.Sig = "unmodelled", res.Stall, "stops: "+res.Stall
		o.Actions = g.named(res.Actions)
	case strings.HasPrefix(res.Stall, KernelStallPrefix) || res.Stall == GorgeTriggerCapStall:
		o.Verdict, o.Why = "stopped", res.Stall
	case rp != nil && rp.err != "":
		o.Verdict, o.Why = "not dealt", rp.err
	case !begun:
		o.Verdict, o.Why = "not dealt", "the game ended before the board began"
	}
	if o.Verdict == "agree" && !cast {
		o.Why = "the card that makes a token was not cast"
	}
	return o
}

// whereAt is the moment a fault showed: step, player to act, mana, what is tapped, the plays
// one engine alone offers and whether the bots' menu has them. It must not fail.
func whereAt(g *GorgeSide, k Side, d *Divergence) (out string) {
	defer func() {
		if x := recover(); x != nil {
			out += fmt.Sprintf(" (the rest of the board can't be read: %v)", x)
		}
	}()
	st := g.E.G
	out = fmt.Sprintf("turn %d %v", st.Turn, st.Step)
	for p := range st.Players {
		out += fmt.Sprintf("; p%d life %d pool %v", p, st.Players[p].Life, st.Players[p].Pool)
	}
	var tapped []string
	for r := range g.id.obj {
		if id, ok := g.object(Ref(r)); ok {
			if o := st.Obj(id); o != nil && o.Zone == state.ZBattlefield && o.Tapped {
				tapped = append(tapped, o.Face().Name)
			}
		}
	}
	out += fmt.Sprintf("; tapped %v", tapped)
	name := func(o string) string {
		if f := objectRef.FindStringSubmatch(o); f != nil {
			var n int
			fmt.Sscanf(f[1], "%d", &n)
			if id, ok := g.object(Ref(n)); ok {
				o += "=" + st.Obj(id).Face().Name
			}
		}
		return o
	}
	var bot []string
	r, real := k.(*realSide)
	if real && d.What == "options" {
		f := r.fork(true)
		bot = actionStrings(f.Step().Options)
	}
	only := func(who string, a, b []string) {
		for _, o := range a {
			if slices.Contains(b, o) {
				continue
			}
			out += "; only " + who + " has " + name(o)
			if bot != nil && slices.Contains(bot, o) {
				out += " (c1's menu has it)"
			} else if bot != nil {
				out += " (c1's menu lacks it)"
			}
		}
	}
	if d.What == "options" {
		only("gorge", d.RefOptions, d.KerOptions)
		only("dirac", d.KerOptions, d.RefOptions)
	}
	return out
}

// traceMenus prints the question both engines ask, and at priority what the bots' menu has.
func traceMenus(w io.Writer, g *GorgeSide, k Side) {
	fmt.Fprintf(w, "        turn %d %v: life %d and %d, pool %v; gorge's plays %v\n", g.E.G.Turn, g.E.G.Step,
		g.E.G.Players[0].Life, g.E.G.Players[1].Life, g.E.G.Players[0].Pool, g.named(g.Step().Options))
	if r, ok := k.(*realSide); ok && r.d.Kind == dirac.DkPriority {
		fmt.Fprintf(w, "        dirac's plays %v; c1's menu %v\n", g.named(r.opts), g.named(r.fork(true).Step().Options))
	}
}

// boardDone ends a board that has had its decisions: no fault.
const boardDone = "board done"

// ready: the board's own part begins, and with it the checks.
func (b *FuzzBoard) ready(g *GorgeSide) bool {
	return atMain(g) && (!b.Rest || g.E.G.Turn > 2)
}

// atMain: p0 has priority in a main phase, where a board begins.
func atMain(g *GorgeSide) bool {
	d := g.E.Pending()
	return d != nil && d.Kind == decision.KPriority && d.Player == 0 && g.E.G.Step == state.StepMain1
}

// boardPolicy makes the maker's cast first (and says so in cast), then mostly plays rather than passes.
func boardPolicy(b *FuzzBoard, cast *bool) Policy {
	r := rand.New(rand.NewPCG(b.Seed, 0x626f617264))
	first, started, rested := b.Maker != "", false, !b.Rest
	return AffordableTargetPolicy(PolicyFunc(func(c *PickCtx) Canon {
		os := c.D.Options
		rested = rested || c.G != nil && b.ready(c.G)
		if !rested && (c.D.Kind == DAttackers || c.D.Kind == DBlockers) {
			for _, a := range os {
				if a.Kind() == ActDone {
					return a
				}
			}
		}
		if c.D.Kind != DPriority {
			return os[r.IntN(len(os))]
		}
		if c.G != nil && !started {
			if !atMain(c.G) {
				for _, a := range os {
					if a.Kind() == ActPass {
						return a
					}
				}
			}
			started = true
		}
		var plays []Canon
		for _, a := range os {
			if a.Kind() == ActPass {
				continue
			}
			if first && a.Kind() == ActCast && c.D.Player == 0 && c.G != nil && strings.HasPrefix(c.G.playName(a), b.Maker+"|") {
				first, *cast = false, true
				return a
			}
			plays = append(plays, a)
		}
		if !rested {
			plays = nil
		}
		eager := 85
		if c.D.Player != 0 {
			eager = 40
		}
		if len(plays) > 0 && r.IntN(100) < eager {
			return plays[r.IntN(len(plays))]
		}
		for _, a := range os {
			if a.Kind() == ActPass {
				return a
			}
		}
		return os[r.IntN(len(os))]
	}))
}

var sigNumbers = regexp.MustCompile(`\[[0-9]+\]|#[0-9]+|0x[0-9a-f]+`)

// boardSig is the fault's kind and the card played: boards with one cause mostly share it.
func boardSig(d *Divergence, m *Matchup) string {
	card := strings.Join(d.Implicates(m), "+")
	field := d.Field
	if d.What == "botmenu" {
		card, _, _ = strings.Cut(d.Detail, "|")
	}
	if d.Field == "panic" {
		card, _, _ = strings.Cut(d.Detail, "\n")
	}
	return sigNumbers.ReplaceAllString(d.What+" "+field, "") + " :: " + sigNumbers.ReplaceAllString(card, "")
}

const (
	takenBackLines = 40 // ways to answer one play that are followed
	takenBackDepth = 40 // answers in one way
)

// takenBack follows the answers of play a on the bot menu, all of them while the budget
// lasts, for one after which the kernel reverses the play. The bots' menu tries every
// play and answer before it lists it, so it should have none.
func (b *botMenu) takenBack(g *GorgeSide, r *realSide, a Canon, key string) *Divergence {
	type node struct {
		f       *realSide
		answers []Canon
	}
	f := r.fork(true)
	if !slices.Contains(f.Step().Options, a) {
		return nil
	}
	src := f.actionSource(a)
	f.s.ClearHeld()
	f.Apply(a)
	open := []node{{f: f}}
	lines, done, halted, cut := 0, 0, 0, false
	var back []Canon
	found := false
	for len(open) > 0 && lines < takenBackLines {
		// depth first, the branch at random
		n := open[len(open)-1]
		open = open[:len(open)-1]
		d := n.f.Step()
		if d.Kind == DPriority || d.Kind == DNone || len(n.answers) >= takenBackDepth {
			lines++
			switch {
			case n.f.s.StallReason() != 0 || len(n.answers) >= takenBackDepth:
				halted++
			case !n.f.s.Held(src):
				done++
			case !found:
				found, back = true, n.answers
			}
			continue
		}
		opts := slices.Clone(d.Options)
		for i := len(opts) - 1; i > 0; i-- {
			j := b.roll(i + 1)
			opts[i], opts[j] = opts[j], opts[i]
		}
		cut = cut || len(opts) > 6
		opts = opts[:min(len(opts), 6)]
		for i, o := range opts {
			c := n.f
			if i < len(opts)-1 {
				c = n.f.fork(true)
				c.Step()
			}
			c.Apply(o)
			open = append(open, node{c, append(slices.Clone(n.answers), o)})
		}
	}
	b.st.note(func() {
		b.st.Followed, b.st.Halted = b.st.Followed+lines, b.st.Halted+halted
		if cut || len(open) > 0 {
			b.st.Cut++
		}
	})
	if !found {
		return nil
	}
	field := "some answers take the play back"
	if done == 0 && halted == 0 && !cut && len(open) == 0 {
		field = "offered and always taken back"
	}
	return &Divergence{What: "botmenu", Field: field, Detail: fmt.Sprintf("%s after %v (%d ways complete it, %d followed)", key, g.named(back), done, lines)}
}

// String is the board in words, a line for each zone that holds something.
func (b *FuzzBoard) String() string {
	var out strings.Builder
	for p := range 2 {
		s := b.Scenario.Seats[fmt.Sprintf("p%d", p)]
		life := int32(20)
		if s.Life != nil {
			life = *s.Life
		}
		fmt.Fprintf(&out, "        p%d life %d energy %d", p, life, b.Energy[p])
		for _, z := range []struct {
			name  string
			cards []string
		}{{"hand", s.Hand}, {"play", s.Battlefield}, {"tapped", s.Tapped}, {"graveyard", s.Graveyard}} {
			if len(z.cards) > 0 {
				fmt.Fprintf(&out, " | %s: %s", z.name, strings.Join(z.cards, ", "))
			}
		}
		for _, a := range s.Attached {
			fmt.Fprintf(&out, " | %s on %s", a.Card, a.To)
		}
		if len(s.Counters) > 0 {
			fmt.Fprintf(&out, " | counters %v", s.Counters)
		}
		out.WriteByte('\n')
	}
	if b.Float != "" {
		fmt.Fprintf(&out, "        first %s with %s floating", b.Maker, b.Float)
		if b.Rest {
			out.WriteString(", and then on to p0's next turn")
		}
		out.WriteByte('\n')
	}
	return out.String()
}

// clone is a copy that shares nothing a shrink step changes.
func (b *FuzzBoard) clone() *FuzzBoard {
	c, sc := *b, *b.Scenario
	sc.Seats = map[string]ScenarioSeat{}
	for k, s := range b.Scenario.Seats {
		s.Attached = slices.Clone(s.Attached)
		s.Hand, s.Battlefield, s.Tapped, s.Graveyard = slices.Clone(s.Hand), slices.Clone(s.Battlefield), slices.Clone(s.Tapped), slices.Clone(s.Graveyard)
		sc.Seats[k] = s
	}
	c.Scenario = &sc
	return &c
}

// shrinkTime is how long one board is cut down: a board of many permanents can take seconds to play.
const shrinkTime = 45 * time.Second

// ShrinkBoard drops cards, counters, energy and low life one at a time while the board
// still shows the same kind of fault, under its own answers or a few other random ones.
func ShrinkBoard(b *FuzzBoard, o BoardOutcome, play func(*FuzzBoard) BoardOutcome) (*FuzzBoard, BoardOutcome) {
	want, start := o.Sig, time.Now()
	try := func(c *FuzzBoard) bool {
		if len(c.Scenario.Seats["p0"].Hand)+len(c.Scenario.Seats["p0"].Battlefield)+len(c.Scenario.Seats["p0"].Graveyard) == 0 {
			return false
		}
		for i := range 6 {
			if time.Since(start) > shrinkTime {
				return false
			}
			x := c.clone()
			if i > 0 {
				x.Seed = c.Seed + uint64(i)*7919
			}
			if got := play(x); got.Sig == want {
				b, o = x, got
				return true
			}
		}
		return false
	}
	for again := true; again; {
		again = false
		for _, key := range []string{"p1", "p0"} {
			for z := range 4 {
				zone := func(s *ScenarioSeat) *[]string {
					return []*[]string{&s.Graveyard, &s.Tapped, &s.Hand, &s.Battlefield}[z]
				}
				s0 := b.Scenario.Seats[key]
				for i := len(*zone(&s0)) - 1; i >= 0; i-- {
					c := b.clone()
					s := c.Scenario.Seats[key]
					l := zone(&s)
					if i >= len(*l) {
						continue
					}
					gone := (*l)[i]
					if z == 2 && gone == c.Maker {
						c.Maker, c.Float, c.Rest = "", "", false
					}
					*l = slices.Delete(*l, i, i+1)
					if z == 3 && !slices.Contains(*l, gone) {
						s.Tapped = slices.DeleteFunc(s.Tapped, func(n string) bool { return n == gone })
						s.Counters = without(s.Counters, gone)
						s.Attached = slices.DeleteFunc(s.Attached, func(a ScenarioAttach) bool { return a.To == gone })
					}
					c.Scenario.Seats[key] = s
					again = try(c) || again
				}
			}
			for i := len(b.Scenario.Seats[key].Attached) - 1; i >= 0; i-- {
				c := b.clone()
				s := c.Scenario.Seats[key]
				s.Attached = slices.Delete(s.Attached, i, i+1)
				c.Scenario.Seats[key] = s
				again = try(c) || again
			}
			for name := range b.Scenario.Seats[key].Counters {
				c := b.clone()
				s := c.Scenario.Seats[key]
				s.Counters = without(s.Counters, name)
				c.Scenario.Seats[key] = s
				again = try(c) || again
			}
			if s := b.Scenario.Seats[key]; s.Life != nil && *s.Life < 20 {
				c := b.clone()
				s.Life = nil
				c.Scenario.Seats[key] = s
				again = try(c) || again
			}
		}
		if b.Energy != [2]int32{} {
			c := b.clone()
			c.Energy = [2]int32{}
			again = try(c) || again
		}
	}
	return b, o
}

func without(m map[string]map[string]int32, name string) map[string]map[string]int32 {
	out := map[string]map[string]int32{}
	for k, v := range m {
		if k != name {
			out[k] = v
		}
	}
	return out
}
