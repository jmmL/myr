package aline

import (
	"cmp"
	"context"
	"errors"
	"runtime"
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/engine/view"
	"github.com/adams-shaun/gorge/organic"
	"github.com/adams-shaun/gorge/server/protocol"
)

// TeachChoice is one choice a person had in a finished game.
type TeachChoice struct {
	Pos  organic.TeachPos
	Kind string // of the question
	Step state.Step
	At   int                 // which of the game's answers it was
	Own  []organic.TeachMove // what the person played from there to the end of the turn
	game *adapter.Game       // Pos is a position of its card table, which lasts as long as a game on it does
}

// TeachChoices replays a game's answers from g, its start, and returns seat's choices, opening hands and cards only luck showed left out.
func TeachChoices(g *adapter.Game, ins []decision.Intent, seat uint8) ([]*TeachChoice, error) {
	var out, turn []*TeachChoice // turn: this turn's
	var d dirac.Decision
	n, played := 0, false // kernel choices noted for the answer being played, and whether it played anything
	g.OnPlay = func(s *dirac.State, a dirac.Action) {
		played = true
		s.StepInto(&d)
		if d.Player != seat || d.N < 2 || organic.TeachChance(s, &d) {
			return
		}
		n++
		m := organic.NewTeachMove(s, a)
		for _, c := range turn {
			c.Own = append(c.Own, m)
		}
	}
	defer func() { g.OnPlay = nil }()
	at := 0
	tapped := false // the last of turn is a play whose mana the person is tapping by hand: it began before the first tap
	for i, in := range ins {
		p := g.Pending()
		if p == nil {
			break
		}
		t := int(g.Board().Turn)
		if t != at {
			at, turn, tapped = t, nil, false
		}
		mine := uint8(p.Player) == seat && p.Kind != decision.KMulligan && t > 0
		if mine && !tapped {
			c := &TeachChoice{game: g, At: i, Kind: string(p.Kind), Step: g.Board().Step}
			g.CopyState(&c.Pos.S)
			c.Pos.Seat, c.Pos.Turn = seat, t
			turn = append(turn, c)
		}
		n, played = 0, false
		if err := g.Submit(in); err != nil {
			return nil, err
		}
		switch {
		case !mine:
		case n > 0:
			out, tapped = append(out, turn[len(turn)-1]), false
		case !played: // a land tapped, or a cast announced, undone or called off
			tapped = true
		default:
			turn, tapped = turn[:len(turn)-1], false
		}
	}
	return out, nil
}

// Lesson is a choice after which the person's game got worse than it had to.
type Lesson struct {
	*TeachChoice
	Best []organic.TeachMove // the better line, from this choice to the end of the turn
	// The shares of games won from here over the same deals, by the better line and by what the person played, and the 95% range of the gain.
	BestWin, OwnWin, Low, High float64
	// Drop is how much of the gain this very choice threw away: a turn that went on well enough after it counts for less.
	Drop float64
	fair bool // the person's own play could be made in the imagined games, and so was what the better one was measured against
}

// TeachWork is how hard to look.
type TeachWork struct {
	Horizon      int // turns the first look plays on before the network scores the game
	Games, Deals int // for each choice, in the first look
	Top          int // how many choices are played out to the end of the game after each pass
	Keep         int // enough lessons (0: one)
	// a choice about to be played out is looked at once more, this hard, for the best line there is
	AgainGames, AgainDeals int
	Look                   int // after so many deals each, a choice that is clear either way is settled
	FinalDeals             int
	Fresh                  int           // the chances shown come from so many deals of their own: those that made it a lesson flatter it (0: not measured again)
	MinGain                float64       // the least gain worth a lesson: the low end of its range has to reach this
	Passes                 bool          // a turn of the person's in which they only waited is looked at too, from its first choice
	MinDrop                float64       // the least drop at the first look that is played out
	Promise                float64       // the least gain that a choice being played out has to go on showing, its last look counted as Look more deals
	Asks                   int64         // no further choice is looked at after so many network answers
	Each                   func(*Lesson) `json:"-"` // hears each choice of the first look, if set
	Stage                  func(string)  `json:"-"` // hears what begins, if set: "look", "again", "play", "fresh"
	// Pause is asked, if set, when the first pass has found nothing and there are choices left for the second: false ends the search.
	Pause func() bool `json:"-"`
}

// DefaultTeachWork takes some 100,000 to 400,000 network answers a game.
var DefaultTeachWork = TeachWork{Horizon: 2, Games: 400, Deals: 64, AgainGames: 1200, AgainDeals: 160, Top: 3, Look: 100, FinalDeals: 400, Fresh: 200, MinGain: 0.05, MinDrop: 0.05, Promise: 0.09, Asks: 400_000}

// What a look at one choice and playing one out take, in network answers, about: only to say beforehand how long a search takes.
const (
	lookAsks   = 9000
	settleAsks = 60000
)

// Range is about how many network answers a search in a game with these choices takes: if the first pass finds a lesson, and at most, up to where it
// pauses if it does.
func (w TeachWork) Range(all []*TeachChoice) (least, most int64) {
	turns, n := w.turns(all), 0
	for _, cs := range turns {
		n += len(cs)
	}
	least = int64(len(turns))*lookAsks + settleAsks
	if w.Pause != nil {
		return least, int64(len(turns))*lookAsks + w.settling(true, false)
	}
	return least, max(least, min(w.Asks, int64(n)*lookAsks)+w.settling(true, n > len(turns)))
}

// settling is about what the playing out of choices still takes at most: a pass's Top, and those of a second pass that is to come. Few of a pass
// that finds nothing are played out for long, so two passes count as one and a half.
func (w TeachWork) settling(first, second bool) (asks int64) {
	if first {
		asks = int64(w.Top) * settleAsks
	}
	if second {
		asks += int64(w.Top) * settleAsks / 2
	}
	return asks
}

// turns are the choices worth a look, by turn.
func (w TeachWork) turns(all []*TeachChoice) (turns [][]*TeachChoice) {
	for i, c := range all {
		if !worthALook(c) && !(w.Passes && c.Pos.S.ActivePlayer() == c.Pos.Seat && (i == 0 || all[i-1].Pos.Turn != c.Pos.Turn)) {
			continue
		}
		if n := len(turns); n > 0 && turns[n-1][0].Pos.Turn == c.Pos.Turn {
			turns[n-1] = append(turns[n-1], c)
		} else {
			turns = append(turns, []*TeachChoice{c})
		}
	}
	return turns
}

// TurnsOf are the choices that the person's own turns open with, in order: the first one from the first main phase on, with the turn's card drawn,
// or in a turn that ended before that its first.
func TurnsOf(all []*TeachChoice) (out []*TeachChoice) {
	for _, c := range all {
		if c.Pos.S.ActivePlayer() != c.Pos.Seat {
			continue
		}
		if n := len(out); n == 0 || out[n-1].Pos.Turn != c.Pos.Turn {
			out = append(out, c)
		} else if out[n-1].Step < state.StepMain1 && c.Step >= state.StepMain1 {
			out[n-1] = c
		}
	}
	return out
}

// InTurn are the choices of the person's own turn n from where it opens (TurnsOf).
func InTurn(all []*TeachChoice, n int) []*TeachChoice {
	for _, c := range TurnsOf(all) {
		if c.Pos.Turn == n {
			i := slices.Index(all, c)
			for j := i; ; j++ {
				if j == len(all) || all[j].Pos.Turn != n {
					return all[i:j]
				}
			}
		}
	}
	return nil
}

// worthALook leaves out waiting: a pass with nothing on the person's mind is judged as part of the choice before it.
func worthALook(c *TeachChoice) bool {
	if c.Kind == string(decision.KBlockers) {
		return true
	}
	return c.Pos.S.ActivePlayer() == c.Pos.Seat && c.Own[0].Kind != dirac.AkPass || c.Own[0].Kind == dirac.AkCast
}

// FindLessons looks through a finished game's choices (TeachChoices) for better play, the clearest lesson first. It first looks at choices with
// games cut short and scored by the network, which costs a tenth of playing them out and is good enough to say where to look, and then plays the
// likeliest ones out to the end of the game (settle): only that makes a lesson. The first pass takes each turn as a whole, from its first choice;
// if that finds nothing, a second one takes the other choices, the turns where most was open first (after w.Pause, if set). step, if set, hears now and then how many network
// answers are still to come, at most, by what it knows then. It returns nothing if t is stopped.
func FindLessons(t *organic.Teacher, all []*TeachChoice, w TeachWork, step func(togo int64)) []*Lesson {
	defer runtime.KeepAlive(all)
	defer func() { t.Horizon = 0 }()
	turns := w.turns(all)
	rest := 0 // choices left to the second pass
	for _, cs := range turns {
		rest += len(cs) - 1
	}
	stage := func(s string) {
		if w.Stage != nil {
			w.Stage(s)
		}
	}
	second := w.Pause == nil                          // the second pass counts among what is to come
	from, looks, looked := t.Asks.Load(), 0, int64(0) // looked: the answers that the looks took
	spent := func() int64 { return t.Asks.Load() - from }
	say := func(left int, settling int64) { // so many turns to look at before the second pass, and answers for playing choices out, at most
		if step == nil {
			return
		}
		each := int64(lookAsks)
		if looks > 0 {
			each = looked / int64(looks)
		}
		if second {
			left += rest
		}
		step(min(each*int64(left), max(w.Asks-spent(), 0)) + settling)
	}
	var found []*Lesson
	look := func(c *TeachChoice, lead []organic.TeachMove) *Lesson {
		stage("look")
		before := t.Asks.Load()
		t.Horizon = w.Horizon
		l := teachChoice(t, c, w.Games, w.Deals, uint64(c.At), lead)
		t.Horizon = 0
		looks++
		looked += t.Asks.Load() - before
		l.Drop = l.BestWin - l.OwnWin
		if w.Each != nil {
			w.Each(l)
		}
		return l
	}
	note := func(l *Lesson) {
		if l.Best[0] != l.Own[0] && l.Drop > w.MinDrop {
			found = append(found, l)
		}
	}
	byDrop := func(a, b *Lesson) int { return cmp.Compare(b.Drop, a.Drop) }
	var tried []*Lesson
	settled := func() (out []*Lesson) { // the likeliest of what the last pass found, played out
		found = slices.DeleteFunc(found, func(f *Lesson) bool { // the second pass can come to a line that the first one has tried
			return slices.ContainsFunc(tried, func(o *Lesson) bool { return o.At == f.At && slices.Equal(o.Best, f.Best) })
		})
		slices.SortStableFunc(found, byDrop)
		top := found[:min(len(found), w.Top)]
		for i, f := range top {
			tried = append(tried, f)
			say(0, int64(len(top)-i)*settleAsks+w.settling(false, second && rest > 0))
			if w.AgainGames > 0 {
				stage("again")
				t.Horizon = w.Horizon
				if l := teachChoice(t, f.TeachChoice, w.AgainGames, w.AgainDeals, uint64(f.At)+1<<32, f.Best); l.Best[0] != l.Own[0] {
					f = l
				}
				t.Horizon = 0
			}
			l := settle(t, f, w)
			if t.Stopped() {
				return nil
			}
			if l != nil {
				if out = append(out, l); len(out) >= w.Keep {
					break
				}
			}
		}
		found = nil
		slices.SortStableFunc(out, byDrop)
		return out
	}
	open := map[int]float64{} // by turn
	say(len(turns), w.settling(true, second && rest > 0))
	for i := len(turns) - 1; i >= 0; i-- {
		c := turns[i][0]
		l := look(c, c.Own)
		open[c.Pos.Turn] = l.OwnWin * (1 - l.OwnWin)
		if k := parts(l.Best, c.Own); k > 0 && k < len(l.Best) && l.Drop > 0 { // the better line leaves the person's at a later choice
			for _, d := range all {
				if d.Pos.Turn == c.Pos.Turn && len(d.Own) == len(c.Own)-k {
					l = look(d, l.Best[k:])
					break
				}
			}
		}
		note(l)
		if t.Stopped() {
			return nil
		}
		say(i, w.settling(true, second && rest > 0))
	}
	if out := settled(); len(out) > 0 || t.Stopped() {
		return out
	}
	if rest > 0 && spent() < w.Asks && w.Pause != nil {
		if !w.Pause() {
			return nil
		}
		second = true
		say(0, w.settling(true, false))
	}
	slices.SortStableFunc(turns, func(a, b []*TeachChoice) int { return cmp.Compare(open[b[0].Pos.Turn], open[a[0].Pos.Turn]) })
	for _, cs := range turns {
		// from the turn's last choice to its first: a better line found late in it is something to improve on for the choices before
		var after *Lesson
		for i := len(cs) - 1; i > 0 && spent() < w.Asks; i-- {
			c := cs[i]
			lead := c.Own
			if after != nil {
				lead = append(slices.Clip(c.Own[:len(c.Own)-len(after.Own)]), after.Best...)
			}
			l := look(c, lead)
			if after != nil {
				l.Drop -= max(0, after.BestWin-after.OwnWin)
			}
			after = l
			note(l)
			if t.Stopped() {
				return nil
			}
			rest--
			say(0, w.settling(true, false))
		}
	}
	return settled()
}

// parts is how many moves a and b have in common before they part.
func parts(a, b []organic.TeachMove) int {
	k := 0
	for k < min(len(a), len(b)) && a[k] == b[k] {
		k++
	}
	return k
}

// settle plays f's two lines out to the end over the same fresh deals, w.Look at a time, until it is clear whether the better one is worth a lesson,
// or no longer likely.
func settle(t *organic.Teacher, f *Lesson, w TeachWork) *Lesson {
	if w.Stage != nil {
		w.Stage("play")
	}
	var own, best organic.TeachScore
	for n := 0; n < w.FinalDeals; n += w.Look {
		s := t.Compare(&f.Pos, [][]organic.TeachMove{f.Own, f.Best}, w.Look, uint64(f.At)+uint64(n+2)<<32)
		if t.Stopped() {
			return nil
		}
		own.Win, own.Followed = append(own.Win, s[0].Win...), append(own.Followed, s[0].Followed...)
		best.Win, best.Followed = append(best.Win, s[1].Win...), append(best.Followed, s[1].Followed...)
		if own.Began() <= 0.9 || best.Began() <= 0.9 {
			return nil
		}
		l := &Lesson{TeachChoice: f.TeachChoice, Best: f.Best, fair: true}
		l.OwnWin, _ = own.Mean()
		l.BestWin, _ = best.Mean()
		g, se := best.Gain(own)
		z := 2.6 // looking several times would otherwise let luck through more often
		l.Low, l.High, l.Drop = g-z*se, g+z*se, g
		if l.Low >= w.MinGain {
			return freshly(t, l, w)
		}
		if w.poor(g, se, n+w.Look, f.BestWin-f.OwnWin) {
			return nil
		}
	}
	return nil
}

// poor says that a gain of g (standard error se) over n deals, after a look that promised looked, is not going to be worth a lesson.
func (w TeachWork) poor(g, se float64, n int, looked float64) bool {
	played, look := float64(n), float64(w.Look)
	return g+1.5*se < w.MinGain || (g*played+looked*look)/(played+look) < w.Promise
}

// freshly puts l's chances on deals that had no say in it, or drops it if they don't bear it out.
func freshly(t *organic.Teacher, l *Lesson, w TeachWork) *Lesson {
	if w.Fresh == 0 {
		return l
	}
	if w.Stage != nil {
		w.Stage("fresh")
	}
	s := t.Compare(&l.Pos, [][]organic.TeachMove{l.Own, l.Best}, w.Fresh, uint64(l.At)+uint64(1)<<48)
	if t.Stopped() {
		return nil
	}
	l.OwnWin, _ = s[0].Mean()
	l.BestWin, _ = s[1].Mean()
	g, se := s[1].Gain(s[0])
	l.Low, l.High, l.Drop = g-1.96*se, g+1.96*se, g
	if g < w.MinGain {
		return nil
	}
	return l
}

// teachNoise is how much better a line has to do than the person's own to be told apart from it at a first look.
const teachNoise = 0.03

// teachChoice looks for the best line from c, starting from the person's own and lead, and scores it against the person's on deals of its own.
func teachChoice(t *organic.Teacher, c *TeachChoice, games, deals int, seed uint64, lead []organic.TeachMove) *Lesson {
	tr := t.NewTree(&c.Pos, c.Own, lead)
	if t.Horizon > 0 { // a position where nothing helps any more, or nothing hurts, is not worth all the games
		first := min(128, games)
		t.Grow(tr, first)
		if m := tr.Mean(); m > 0.01 && m < 0.99 {
			t.Grow(tr, games-first)
		}
	} else {
		t.Grow(tr, games)
	}
	line, _ := tr.Best(max(8, games/100))
	lines := [][]organic.TeachMove{c.Own}
	for _, l := range append([][]organic.TeachMove{lead, line}, tr.Promising(4, 8)...) {
		if len(l) > 0 && !slices.ContainsFunc(lines, func(x []organic.TeachMove) bool { return slices.Equal(x, l) }) {
			lines = append(lines, l)
		}
	}
	// which line is best is settled on one set of deals and how good it is on another, or the choice would flatter it
	// (first on a quarter of the deals, where most lines fall behind)
	first := t.Compare(&c.Pos, lines, deals/4, seed^0x6669727374)
	mean := func(x organic.TeachScore) float64 { m, _ := x.Mean(); return m }
	order := make([]int, len(lines)-1)
	for i := range order {
		order[i] = i + 1
	}
	slices.SortStableFunc(order, func(a, b int) int { return cmp.Compare(mean(first[b]), mean(first[a])) })
	keep, own := [][]organic.TeachMove{c.Own}, mean(first[0])
	for _, i := range order {
		if len(keep) < 3 && mean(first[i]) > own {
			keep = append(keep, lines[i])
		}
	}
	if len(keep) == 1 {
		return &Lesson{TeachChoice: c, Best: c.Own, OwnWin: own, BestWin: own}
	}
	lines = keep
	b := 0
	pick := t.Compare(&c.Pos, lines, deals, seed^0x7069636b)
	own = mean(pick[0])
	for i := 1; i < len(lines); i++ {
		if mean(pick[i]) > max(own+teachNoise, mean(pick[b])) {
			b = i
		}
	}
	l := &Lesson{TeachChoice: c, Best: lines[b]}
	if b == 0 {
		l.OwnWin, l.BestWin = own, own
		return l
	}
	s := t.Compare(&c.Pos, [][]organic.TeachMove{c.Own, lines[b]}, deals, seed^0x73636f7265)
	l.fair = s[0].Began() > 0.9 && s[1].Began() > 0.9
	l.OwnWin, _ = s[0].Mean()
	l.BestWin, _ = s[1].Mean()
	g, se := s[1].Gain(s[0])
	l.Low, l.High = g-1.96*se, g+1.96*se
	return l
}

var errStopped = errors.New("teacher: stopped")

// Show is what a shown line is played with.
type Show struct {
	Games int                       // imagined games behind each position's Win (0: none, and no Win)
	Each  func(protocol.LessonStep) // hears each position as it is reached, if set
	Real  *Shuffles                 // the played game's shuffles, which the shown one repeats (nil: its own)
	// Bots answers for each seat where the line has nothing to say, as the seat's bot would at the table (nil: the network's favourite)
	Bots [2]*Seat
}

// ShowLine plays g on to its end and returns the position after each play. first are answers to give first (the start of a play the lesson
// is in the middle of); then comes line, and after it what the bots do. With own set, first are all the answers there are: the game as it was.
// The cards are the played game's own: both libraries lie as they lay, and Real keeps the shuffles.
func ShowLine(t *organic.Teacher, g *adapter.Game, seat uint8, first []decision.Intent, line []organic.TeachMove, own bool, w Show) ([]protocol.LessonStep, error) {
	if w.Real != nil && !own {
		w.Real.Follow(g)
	}
	play := organic.TeachLine{Moves: line, Turn: int(g.Board().Turn)}
	look := func(by uint8, say []string) protocol.LessonStep {
		p := protocol.LessonStep{View: view.Project(g.Board(), g.Chars(), state.PlayerID(seat), nil), Seat: state.PlayerID(by), Say: say}
		if w.Games > 0 {
			win := winFrom(t, g, seat, play.Left(), w.Games)
			p.Win = &win
		}
		if w.Each != nil {
			w.Each(p)
		}
		return p
	}
	out := []protocol.LessonStep{look(seat, []string{})}
	pick := func(s *dirac.State, d *dirac.Decision) (dirac.Action, error) {
		if d.Player == seat {
			if i := play.Pick(s, d); i >= 0 {
				return d.Options[i], nil
			}
		}
		return t.Pick(s, d), nil
	}
	var say []string
	var by uint8
	flush := func() {
		if len(say) > 0 {
			out = append(out, look(by, say))
			say = nil
		}
	}
	var now dirac.State
	for k := 0; g.Pending() != nil && k < 2000; k++ {
		if t.Stopped() {
			return nil, errStopped
		}
		g.CopyState(&now)
		d := g.Pending().Clone()
		var in decision.Intent
		var err error
		if k < len(first) {
			in = first[k]
		} else if own {
			break
		} else if b := w.Bots[d.Player&1]; b != nil && (uint8(d.Player) != seat || !play.On(&now)) {
			in, err = b.DecideGame(context.Background(), g.Fork(), *d)
		} else {
			in, err = walk(g, d, pick)
		}
		if err != nil {
			return nil, err
		}
		words := sayAnswer(d, in)
		if NewPlay(d.Kind) && len(words) > 0 {
			flush()
		}
		if d.ManaPayment != nil && d.Options[in.Choices[0]].Kind == decision.OptCancelCast {
			say = nil // the cast it named never was
		}
		if len(say) == 0 {
			by = uint8(d.Player)
		}
		say = append(say, words...)
		if err := g.Submit(in); err != nil {
			return nil, err
		}
		// the play is over once nothing waits and no question about it is open: show it before anything else happens
		if b, d := g.Board(), g.Pending(); len(b.Stack) == 0 && !inFight(b) && (d == nil || d.Kind == decision.KPriority) {
			flush()
		}
	}
	flush()
	if g.Board().Over && !out[len(out)-1].View.Over { // it ended with nothing to say, as when a player has no card to draw
		out = append(out, look(by, []string{}))
	}
	return out, nil
}

// inFight says attackers are declared and their damage is still to come.
func inFight(b *state.Game) bool {
	switch b.Step {
	case state.StepDeclareAttackers, state.StepDeclareBlockers, state.StepCombatDamage:
		return !b.Over
	}
	return false
}

// NewPlay says a question of this kind is where a play begins; the others are about one under way.
func NewPlay(k decision.Kind) bool {
	return k == decision.KPriority || k == decision.KAttackers || k == decision.KBlockers
}

// sayAnswer is an answer in the board's words; a pass, an order of triggers and a land tapped for mana say nothing. The words of a new play begin with its name.
func sayAnswer(d *decision.Decision, in decision.Intent) (out []string) {
	if d.Kind == decision.KTriggerOrder || d.ManaPayment != nil {
		return nil
	}
	for _, c := range in.Choices {
		o := d.Options[c]
		w := o.Label
		if w != "" && w[0] >= '0' && w[0] <= '9' && strings.Contains(w, " to ") {
			continue // how damage is dealt out
		}
		if o.Kind == "activate" && strings.HasPrefix(w, "Tap ") && strings.HasSuffix(w, " for mana") {
			continue
		}
		switch o.Kind {
		case "pass", "no":
			continue
		case "ability", "activate":
			w, _, _ = strings.Cut(w, ": ") // the card's own words are on the card
		case "cast":
			w = "Cast " + w
		case "play_land":
			w = "Play " + w
		case "sacrifice":
			w = "Sacrifice " + w
		case "bottom":
			w = w + " to the Bottom"
		case "attacker":
			if len(out) == 0 {
				out = append(out, "Attack")
			}
		default:
			if d.Kind == decision.KTarget {
				w = "Target " + w
			}
		}
		if n := len(out) - 1; o.Kind == "attacker" && slices.Contains(out, w) || n >= 0 && out[n] == w {
			continue
		}
		out = append(out, w)
	}
	id := ""
	if in.Payment != nil {
		id = in.Payment.ActionID
	} else if in.Announce != nil {
		id = in.Announce.ActionID
	}
	for _, a := range d.PaymentActions {
		if a.ID == id {
			out = append(out, "Cast "+a.Label)
		}
	}
	return out
}

// winFrom is the share of games seat wins from g's position by line, both players then going on as the network does, over fresh deals of what seat can't see.
func winFrom(t *organic.Teacher, g *adapter.Game, seat uint8, line []organic.TeachMove, games int) float64 {
	if b := g.Board(); b.Over {
		if !b.Draw && uint8(b.Winner) == seat {
			return 1
		}
		return 0
	}
	p := &organic.TeachPos{Seat: seat, Turn: int(g.Board().Turn)}
	g.CopyState(&p.S)
	defer runtime.KeepAlive(g) // its card table with it
	m, _ := t.Compare(p, [][]organic.TeachMove{line}, games, 0x77696e)[0].Mean()
	return m
}
