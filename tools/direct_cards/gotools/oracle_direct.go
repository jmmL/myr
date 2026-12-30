package oracle

// Laid over the engine by tools/direct_cards (private top/main): card tests played on dirac alone, in the settings the bot
// trains and plays with, judged against what the test expects. gorge plays no part. The steps mean what they mean to gorge's
// runner (engine/rules/oracle_run.go do, answer, check); where the two differ, it says so.

import (
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"slices"
	"strconv"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/rules"
	"github.com/adams-shaun/gorge/engine/state"
)

// The verdicts of a direct run.
const (
	DirectPass       = "pass"
	DirectWrong      = "wrong"       // the game played, and the result isn't what the test expects
	DirectNotOffered = "not-offered" // the bot has no such play, target or answer
	DirectNotAsked   = "not-asked"   // the result is right so far, but a choice the test makes was never asked
	DirectStopped    = "stopped"     // the engine stopped or crashed
	DirectRefused    = "refused"     // the engine doesn't play one of the cards
	DirectCant       = "cant"        // the test uses something this runner has no way to do
)

// DirectResult is one test's outcome.
type DirectResult struct {
	Case    string   `json:"case"`
	Verdict string   `json:"verdict"`
	Fails   []string `json:"fails,omitempty"`
	Notes   []string `json:"notes,omitempty"` // expectations this runner can't read, and payments the bot isn't asked about
	Log     []string `json:"log,omitempty"`
}

// BotConfig is what the current bot trains and plays with: organic/env.go NewEnv and gameConfig with c1's all_options and
// keep_hand for both seats. One thing differs: forced choices are asked too (NoElide), so that a test can stop at each priority.
func BotConfig() dirac.Config {
	c := dirac.PlayConfig()
	c.AutoTrample, c.PlanFees = true, true
	c.OfferAll, c.KeepHand = 3, 3
	c.NoElide = true
	return c
}

// errNotOffered and errCant are why a step can't be played.
type stepErr struct{ verdict, msg string }

func (e stepErr) Error() string { return e.msg }
func notOffered(f string, a ...any) error {
	return stepErr{DirectNotOffered, fmt.Sprintf(f, a...)}
}
func cant(f string, a ...any) error { return stepErr{DirectCant, fmt.Sprintf(f, a...)} }

type directRun struct {
	g       *adapter.Scen
	n       *rules.ScenNames
	targets []string
	answers []rules.ScenAnswer
	log     []string
	extra   []string
	notes   []string
	pre     map[int]bool // this step's expectations already read at the attack declaration
}

// RunDirect plays one test. alter changes the bot's settings, for a comparison (nil: none).
func (c *Corpus) RunDirect(bc *BridgeCase, table BridgeTable, alter func(*dirac.Config)) (res DirectResult) {
	res.Case = bc.ID()
	r := &directRun{}
	end := func(verdict string, f string, a ...any) DirectResult {
		if verdict != DirectStopped && res.Verdict == DirectWrong {
			verdict = DirectWrong // what already went wrong counts, whatever ended the test
		}
		res.Verdict, res.Log, res.Notes = verdict, r.log, r.notes
		res.Fails = append(res.Fails, fmt.Sprintf(f, a...))
		return res
	}
	defer func() {
		if p := recover(); p != nil {
			end(DirectStopped, "crash: %v", p)
		}
	}()
	sc, err := rules.ScenDecode(bc.Raw)
	if err != nil {
		return end(DirectCant, "%v", err)
	}
	if why, err := rules.OracleScenarioStartFields(bc.Raw); err != nil || why != "" {
		return end(DirectCant, "no start for: %s %v", why, err)
	}
	lay, err := BridgeScenario(bc)
	if err != nil {
		return end(DirectCant, "layout: %v", err)
	}
	m, err := c.ScenarioMatchup(lay, 0)
	if err != nil {
		return end(DirectCant, "start: %v", err)
	}
	var names []string
	for s := 0; s < m.NSeat(); s++ {
		for _, cd := range m.SeatDeck(s) {
			if n := cd.Faces[0].Name; !slices.Contains(names, n) {
				names = append(names, n)
			}
		}
	}
	set, err := table(names)
	if err != nil {
		return end(DirectCant, "table: %v", err)
	}
	tbl, err := bridgeTable(set, c.Reg, m)
	if err != nil {
		var re *cardset.RefusedError
		if errors.As(err, &re) {
			return end(DirectRefused, "%s: %s (%s)", re.Card, re.Status, re.Reason)
		}
		return end(DirectCant, "table: %v", err)
	}
	st, err := kernelStart(m.Start)
	if err != nil {
		return end(DirectCant, "%v", err)
	}
	cfg := BotConfig()
	if alter != nil {
		alter(&cfg)
	}
	if r.g, err = adapter.NewScen(set, tbl, c.Reg, [][]*cards.Card{m.SeatDeck(0), m.SeatDeck(1)}, rules.SeedForStarter(1, 2, 0), cfg, st); err != nil {
		return end(DirectCant, "%v", err)
	}
	r.n = rules.NewScenNames(r.g.Board())
	if err := r.setup(sc); err != nil {
		return end(verdictOf(err), "setup: %v", err)
	}
	if !r.g.PlacesShields() {
		for _, p := range sc.Setup {
			for _, cs := range p.Counters {
				if cs["SHIELD"] > 0 {
					return end(DirectCant, "a shield counter that no card of the game could have placed")
				}
			}
		}
	}
	asked := true
	for i, s := range sc.Steps {
		r.pre = nil
		err := r.do(s)
		if why := r.g.StallReason(); why != "" {
			return end(DirectStopped, "step %d (%s): the engine stopped: %s", i, s.Op, why)
		}
		if err != nil {
			return end(verdictOf(err), "step %d (%s): %v", i, s.Op, err)
		}
		for _, x := range r.extra {
			res.Fails, res.Verdict = append(res.Fails, fmt.Sprintf("after step %d (%s): %s", i, s.Op, x)), DirectWrong
		}
		r.extra = nil
		r.dropPayments()
		if len(r.answers)+len(r.targets) > 0 {
			j, _ := json.Marshal([]any{r.answers, r.targets})
			asked = false
			res.Fails = append(res.Fails, fmt.Sprintf("step %d (%s): never asked: %s", i, s.Op, j))
		}
		for j, x := range s.Expect {
			if r.pre[j] {
				continue
			}
			bad, err := r.check(x)
			if err != nil {
				return end(verdictOf(err), "after step %d (%s): %v", i, s.Op, err)
			}
			for _, b := range bad {
				res.Fails, res.Verdict = append(res.Fails, fmt.Sprintf("after step %d (%s): %s", i, s.Op, b)), DirectWrong
			}
		}
	}
	for _, x := range sc.Expect {
		bad, err := r.check(x)
		if err != nil {
			return end(verdictOf(err), "%v", err)
		}
		for _, b := range bad {
			res.Fails, res.Verdict = append(res.Fails, b), DirectWrong
		}
	}
	if res.Verdict == "" {
		res.Verdict = DirectPass
		if !asked {
			res.Verdict = DirectNotAsked
		}
	}
	res.Log, res.Notes = r.log, r.notes
	return res
}

func verdictOf(err error) string {
	var s stepErr
	if errors.As(err, &s) {
		return s.verdict
	}
	return DirectWrong
}

func (r *directRun) note(f string, a ...any) {
	if s := fmt.Sprintf(f, a...); !slices.Contains(r.notes, s) {
		r.notes = append(r.notes, s)
	}
}

func (r *directRun) logf(f string, a ...any) { r.log = append(r.log, fmt.Sprintf(f, a...)) }

// over reports that nobody is asked anything any more.
func (r *directRun) over() bool { return r.g.Ask() == nil || r.g.Board().Over }

// setup drives to the first main phase of the test's turn.
func (r *directRun) setup(sc rules.ScenCase) error {
	turn := 1
	if sc.Turn != nil {
		turn = *sc.Turn
	}
	b := r.g.Board()
	if b.StartingPlayer != 0 && b.Active != 0 {
		return cant("seat 0 does not start")
	}
	for p, key := range []string{"p0", "p1"} {
		if err := r.n.Bind(p, sc.Setup[key]); err != nil {
			return cant("%v", err)
		}
	}
	r.answers = slices.Clone(sc.SetupAnswers)
	seeded := false
	for range 400 * turn {
		if !seeded && b.Turn == int32(turn) && b.Step == state.StepMain1 {
			seeded = true
			for p, key := range []string{"p0", "p1"} {
				s := sc.Setup[key]
				if s.Mana != "" {
					r.mana(uint8(p), s.Mana)
				}
				for _, pc := range s.PlayerCounters {
					ok := true
					r.g.StandIn(func(k *dirac.State) { ok = k.StandInPlayerCounter(uint8(p), pc.Kind, pc.N) })
					if !ok {
						return cant("the kernel keeps no %s player counter", pc.Kind)
					}
				}
			}
		}
		if r.over() {
			return stepErr{DirectStopped, "the game stopped " + r.g.StallReason()}
		}
		d := r.g.Ask()
		if d.Kind == decision.KPriority && b.Step == state.StepMain1 && b.Turn == int32(turn) && len(b.Stack) == 0 {
			r.answers = nil
			return nil
		}
		if err := r.answer(d); err != nil {
			return err
		}
	}
	return cant("never reached turn %d", turn)
}

func (r *directRun) mana(p uint8, mana string) {
	r.logf("mana p%d +%s", p, mana)
	r.g.StandIn(func(s *dirac.State) {
		for _, ch := range mana {
			s.StandInMana(p, strings.IndexRune("WUBRGC", ch), 1)
		}
	})
}

func (r *directRun) submit(d *decision.Decision, choices []int, why string) error {
	var labels []string
	for _, c := range choices {
		labels = append(labels, d.Options[c].Label)
	}
	r.logf("[%s] p%d %s -> %q of %d", why, d.Player, d.Kind, labels, len(d.Options))
	err := r.g.Answer(choices)
	if err != nil && d.Kind == decision.KAttackers && d.RequiredChosen(choices) < d.RequiredQuota() {
		r.logf("a creature that must attack is added (CR 508.1d): %v", err)
		choices = d.FitRequired(choices)
		err = r.g.Answer(choices)
	}
	if err != nil && len(choices) > 1 {
		// One player can stand for several targets, an option each: which one fits depends on the pick's place.
		for _, c := range r.twins(d, choices) {
			if r.g.Answer(c) == nil {
				return nil
			}
		}
	}
	if err != nil {
		return notOffered("%s %v refused: %v: %s", d.Kind, choices, err, rules.ScenOptions(d))
	}
	return nil
}

// twins is choices with options swapped for others that read the same.
func (r *directRun) twins(d *decision.Decision, choices []int) (out [][]int) {
	var walk func(int, []int)
	walk = func(i int, c []int) {
		if i == len(choices) {
			out = append(out, slices.Clone(c))
			return
		}
		w := d.Options[choices[i]]
		for _, o := range d.Options {
			if o.Obj == w.Obj && o.Player == w.Player && o.Label == w.Label && o.Kind == w.Kind && !slices.Contains(c, o.Index) {
				walk(i+1, append(slices.Clone(c), o.Index))
			}
		}
	}
	if len(choices) <= 4 {
		walk(0, nil)
	}
	return out
}

// answer answers one decision: priority is passed, the test's targets and answers are used in order, and anything the test
// says nothing about takes the runner's plain default.
func (r *directRun) answer(d *decision.Decision) error {
	if d.Kind == decision.KPriority {
		for _, o := range d.Options {
			if o.Kind == "pass" {
				return r.g.Answer([]int{o.Index})
			}
		}
		return cant("priority with no pass")
	}
	if d.Kind == decision.KTarget && len(r.targets) > 0 {
		used, groups := map[int]bool{}, map[string]bool{}
		var choices []int
		for len(r.targets) > 0 && len(choices) < max(d.Max, 1) {
			i, err := r.n.Match(d, r.targets[0], used, groups)
			if err != nil {
				return err
			}
			if i < 0 {
				if len(choices) == 0 {
					return notOffered("target %q: %s", r.targets[0], rules.ScenOptions(d))
				}
				break
			}
			r.targets, used[i] = r.targets[1:], true
			if g := d.Options[i].Group; g != "" {
				groups[g] = true
			}
			choices = append(choices, i)
		}
		return r.submit(d, choices, "target")
	}
	for i := 0; i < len(r.answers); i++ {
		a := r.answers[i]
		if a.Kind != string(d.Kind) && a.Kind != "any" {
			continue
		}
		choices, err := r.match(d, a.Pick)
		if err != nil {
			return err
		}
		if len(choices) < len(a.Pick) {
			switch miss := a.Pick[len(choices)]; {
			case len(choices) > 0 && len(choices) >= d.Max:
				// The kernel asks for these one at a time.
				a.Pick = a.Pick[len(choices):]
				r.answers = slices.Clone(r.answers)
				r.answers[i] = a
				return r.submit(d, choices, "answer")
			case a.Kind == "any" && len(a.Pick) == 1 && rules.ScenYesNo(miss):
				continue
			case a.Kind == "any" && r.payment(miss):
				r.dropAnswer(i, "the bot's payments are made for it: "+strings.Join(a.Pick, ", "))
				i--
				continue
			case a.Kind == "any" && miss == "Continue":
				r.dropAnswer(i, "nothing to acknowledge: Continue")
				i--
				continue
			case a.Kind == "any" && d.Min == 0 && (d.Kind == decision.KModes || len(d.Options) > 0 && d.Options[0].Kind == "zone"):
				continue // one more mode, or one more place to search, asked for by itself
			case a.Kind == "any" && len(d.Options) == 1 && d.Min == 1 && d.Options[0].Kind == "yes":
				continue // nothing to choose
			}
			return notOffered("answer %q to %s: %s", a.Pick[len(choices)], d.Kind, rules.ScenOptions(d))
		}
		if a.Seat != nil && int(d.Player) != *a.Seat {
			return stepErr{DirectWrong, fmt.Sprintf("answer %q is asked of p%d, the test says p%d", a.Pick, d.Player, *a.Seat)}
		}
		r.answers = slices.Delete(slices.Clone(r.answers), i, i+1)
		// Two questions of the test can be one of the kernel's (which card to keep, which to put away).
		for len(choices) < d.Min && i < len(r.answers) && r.answers[i].Kind == a.Kind {
			more, err := r.match(d, append(slices.Clone(a.Pick), r.answers[i].Pick...))
			if err != nil || len(more) < len(a.Pick)+len(r.answers[i].Pick) {
				break
			}
			a.Pick = append(slices.Clone(a.Pick), r.answers[i].Pick...)
			choices, r.answers = more, slices.Delete(r.answers, i, i+1)
		}
		if !d.Repeatable && len(choices) < d.Min && d.Min == len(d.Options) {
			for _, o := range d.Options { // the rest is forced: only the order was open
				if !slices.Contains(choices, o.Index) {
					choices = append(choices, o.Index)
				}
			}
		}
		return r.submit(d, choices, "answer")
	}
	choices := r.g.KeepCopied() // choosing new targets for a copy is optional (CR 707.10c)
	if d.Kind == decision.KChoose && len(d.Options) == 2 {
		for _, o := range d.Options { // "you may": yes, as for an optional trigger
			if o.Kind == "yes" {
				choices = []int{o.Index}
			}
		}
	}
	switch d.Kind {
	case decision.KTriggerOptional:
		for _, o := range d.Options {
			if o.Kind == "yes" {
				choices = []int{o.Index}
			}
		}
	case decision.KTriggerOrder, decision.KArrange:
		for _, o := range d.Options {
			choices = append(choices, o.Index)
		}
	}
	if choices == nil {
		for i := 0; i < d.Min && i < len(d.Options); i++ {
			choices = append(choices, i)
		}
		if fit, ok := rules.ScenSumFit(d, choices); ok {
			choices = fit
		}
	}
	return r.submit(d, choices, "default")
}

// match finds picks among d's options, as many as it can: fewer than asked for when one isn't there or d takes no more.
func (r *directRun) match(d *decision.Decision, picks []string) (choices []int, err error) {
	used := map[int]bool{}
	for _, p := range picks {
		if len(choices) > 0 && len(choices) >= d.Max {
			break
		}
		u := used
		if d.Kind == decision.KModes && d.Repeatable {
			u = nil
		}
		j, err := r.matchOne(d, p, u)
		if err != nil {
			return nil, err
		}
		if j < 0 {
			break
		}
		used[j] = true
		choices = append(choices, j)
	}
	return choices, nil
}

var manaPick = regexp.MustCompile(`^(Add |Tap ?|any color$|[WUBRGC{}]+$|$)`)
var number = regexp.MustCompile(`\d+`)
var countWord = regexp.MustCompile(`\b1 ([a-z])`)

// matchOne finds one pick. The kernel's play surface words some options otherwise than gorge's; those words are read here.
func (r *directRun) matchOne(d *decision.Decision, pick string, used map[int]bool) (int, error) {
	j, err := r.n.Match(d, pick, used, nil)
	if err != nil || j >= 0 {
		return j, err
	}
	for _, p := range []string{countWord.ReplaceAllString(pick, "a $1"), strings.TrimPrefix(pick, "Keep "),
		strings.TrimPrefix(pick, "Apply "), strings.TrimPrefix(pick, "Activate ")} {
		if p != pick && p != "" {
			if j, err := r.n.Match(d, p, used, nil); err != nil || j >= 0 {
				return j, err
			}
		}
	}
	low := strings.ToLower(pick)
	find := func(f func(decision.Option) bool) int {
		return slices.IndexFunc(d.Options, func(o decision.Option) bool { return !used[o.Index] && f(o) })
	}
	decline := low == "do not pay" || low == "decline"
	switch {
	case strings.Contains(low, "itself"):
		return find(func(o decision.Option) bool { return o.Label == "Copy nothing" }), nil
	case decline:
		return find(func(o decision.Option) bool {
			return o.Kind == "trigger_cost_decline" || o.Mode == decision.ModeUnlessDecline
		}), nil
	case low == "entwined":
		return find(func(o decision.Option) bool { return o.Kind == "kicker" && o.Label == "Kicked" }), nil
	case d.Options[0].Kind == "multikick":
		n := 1
		if m := number.FindString(low); m != "" {
			n, _ = strconv.Atoi(m)
		}
		return find(func(o decision.Option) bool { return o.Kind == "multikick" && o.Amount == n }), nil
	case strings.HasPrefix(low, "pay ") || number.FindString(low) == low:
		return find(func(o decision.Option) bool {
			return o.Kind == "pay_life" || o.Kind == "trigger_cost_pay" || o.Mode == decision.ModeUnlessPay
		}), nil
	case strings.HasPrefix(low, "second"):
		return find(func(o decision.Option) bool { return o.Kind == "primary" }), nil // Deem Inferior: "second from the top or on the bottom"
	case strings.HasPrefix(low, "(planeswalker"):
		return find(func(o decision.Option) bool { return o.Battle != 0 }), nil
	case low == "trigger":
		return find(func(o decision.Option) bool { x := r.g.Board().Obj(o.Obj); return x != nil && x.Ability != nil }), nil
	case low == "shield":
		return find(func(o decision.Option) bool {
			x := r.g.Board().Obj(o.Obj)
			return x != nil && slices.ContainsFunc(x.Counters, func(c state.Counter) bool { return c.Kind == "SHIELD" })
		}), nil
	case d.Kind == decision.KTriggerOrder:
		// A trigger the engine makes itself (evoke's sacrifice, evolve) carries its source's name and no text.
		n := 0
		for _, o := range d.Options {
			if !used[o.Index] && !strings.Contains(o.Label, ":") {
				j, n = o.Index, n+1
			}
		}
		if n == 1 {
			return j, nil
		}
	}
	return -1, nil
}

// payment reports whether a pick names a permanent that could pay: the bot isn't asked which lands or mana creatures to tap.
func (r *directRun) payment(pick string) bool {
	p := strings.ToLower(strings.TrimPrefix(pick, "Activate "))
	if manaPick.MatchString(pick) || p == "eldrazi spawn" { // a colour, "Add R", or a token already sacrificed for mana
		return true
	}
	b := r.g.Board()
	for i := range 2 {
		for _, id := range b.Zone(state.ZBattlefield, state.PlayerID(i)) {
			o := b.Obj(id)
			f := o.Face()
			if f == nil || len(f.ManaAbilities()) == 0 && !slices.Contains(f.Types, "Land") {
				continue
			}
			ref, err := r.n.Resolve(pick)
			name := strings.ToLower(f.Name)
			if strings.Contains(p, name) || len(p) > 3 && strings.HasPrefix(name, p) || err == nil && ref == id {
				return true
			}
		}
	}
	return false
}

func (r *directRun) dropAnswer(i int, why string) {
	r.note("%s", why)
	r.answers = slices.Delete(slices.Clone(r.answers), i, i+1)
}

// dropPayments sets aside the answers of a finished step that only say how to pay.
func (r *directRun) dropPayments() {
	for i := 0; i < len(r.answers); {
		if a := r.answers[i]; a.Kind == "any" && !slices.ContainsFunc(a.Pick, func(p string) bool { return p != "Continue" && !r.payment(p) }) {
			r.dropAnswer(i, "the bot's payments are made for it: "+strings.Join(a.Pick, ", "))
		} else {
			i++
		}
	}
}

func (r *directRun) untilPriority() error {
	for range 200 {
		if r.over() || r.g.Ask().Kind == decision.KPriority {
			return nil
		}
		if err := r.answer(r.g.Ask()); err != nil {
			return err
		}
	}
	return cant("decisions never returned to priority")
}

func (r *directRun) priority(seat int, op string) (*decision.Decision, error) {
	d := r.g.Ask()
	if d == nil || d.Kind != decision.KPriority || int(d.Player) != seat {
		got := "nothing is asked"
		if d != nil {
			got = fmt.Sprintf("%s is asked of p%d", d.Kind, d.Player)
		}
		return nil, stepErr{DirectWrong, fmt.Sprintf("%s: p%d does not hold priority: %s", op, seat, got)}
	}
	return d, nil
}

// pick is the option a cast or activate step names.
func (r *directRun) pick(st rules.ScenStep, id state.ObjID, d *decision.Decision) (int, error) {
	plain := -1
	if st.Op == "cast" {
		want := rules.ScenCastMode(st, r.g.Board().Obj(id))
		has := func(w string) bool {
			return slices.ContainsFunc(d.Options, func(o decision.Option) bool {
				return o.Obj == id && o.Kind == "cast" && rules.ScenCastModeMatches(o, w)
			})
		}
		if !has(want) { // the kernel's own words for the same cast
			if want == "replicated" {
				want = "kicked"
			} else if base, _, ok := strings.Cut(want, "_"); ok && has(base) {
				want = base
			}
		}
		for _, o := range d.Options {
			if o.Obj != id || o.Kind != "cast" {
				continue
			}
			if rules.ScenCastModeMatches(o, want) {
				if plain = o.Index; want != "" {
					return plain, nil
				}
				break
			}
			if want == "" && plain < 0 && !strings.HasPrefix(o.Mode, "kicked") {
				plain = o.Index
			}
		}
	} else {
		for _, o := range d.Options {
			if o.Obj != id || !rules.ScenActivateKind(o.Kind) {
				continue
			}
			granted := o.SVar != "" || o.GrantSource != 0 || o.GainedSource != 0 || o.Keyword != ""
			if (st.Ability == "" || rules.ScenLabel(o.Label, st.Ability)) &&
				(st.AbilityIndex == nil || granted && st.Ability != "" || o.Ability == *st.AbilityIndex) {
				return o.Index, nil
			}
		}
	}
	if plain >= 0 && st.CastMode == "" {
		// The test floats all the mana a cast takes. Where the lands could pay for the plain cast as well, it means the cast
		// that the floating mana pays for.
		w, only := d.Options[plain], -1
		same := func(a, b decision.Option) bool {
			return a.Obj == b.Obj && a.Kind == b.Kind && a.Mode == b.Mode && a.AltCostIndex == b.AltCostIndex && a.Label == b.Label
		}
		r.g.LandsTapped(uint8(d.Player), id, func() {
			t := r.g.Ask()
			if t == nil || slices.ContainsFunc(t.Options, func(o decision.Option) bool { return same(o, w) }) {
				return
			}
			for _, o := range d.Options {
				if o.Obj == id && o.Kind == "cast" && slices.ContainsFunc(t.Options, func(x decision.Option) bool { return same(o, x) }) {
					only = o.Index
				}
			}
		})
		if only >= 0 {
			plain = only
		}
	}
	if plain < 0 && strings.EqualFold(st.Ability, "face up") {
		for _, o := range d.Options {
			if o.Obj == id && o.Kind == "turn_face_up" {
				return o.Index, nil
			}
		}
	}
	if plain < 0 {
		if st.Op == "activate" && r.manaAbility(st, id) {
			return -1, cant("a mana ability on its own: the bot's menu has none (%s)", st.Card)
		}
		return -1, notOffered("%s %s %s%s: %s", st.Op, st.Card, st.CastMode, st.Ability, rules.ScenOptions(d))
	}
	return plain, nil
}

// manaAbility reports whether an activate step means an ability that makes mana: it names one, or its card has no other.
func (r *directRun) manaAbility(st rules.ScenStep, id state.ObjID) bool {
	o := r.g.Board().Obj(id)
	if o == nil || o.Face() == nil {
		return false
	}
	f := o.Face()
	mana := slices.DeleteFunc(slices.Clone(f.ManaAbilities()), func(sa *cards.SA) bool {
		return sa.Params["Planeswalker"] != "" // a loyalty ability is no mana ability (CR 605.1a)
	})
	if st.AbilityIndex != nil && *st.AbilityIndex < len(f.Abilities) {
		return slices.Contains(mana, f.Abilities[*st.AbilityIndex])
	}
	for _, sa := range f.Abilities {
		if slices.Contains(mana, sa) || sa.Kind != "AB" {
			continue
		}
		if st.Ability == "" && sa.Params["ActivationZone"] == "" ||
			st.Ability != "" && (sa.Params["Planeswalker"] != "" || !manaPick.MatchString(st.Ability)) && rules.ScenLabel(sa.Params["SpellDescription"]+" "+sa.API, st.Ability) {
			return false
		}
	}
	l := strings.ToLower(st.Ability)
	return len(mana) > 0 || strings.HasPrefix(l, "add ") || strings.Contains(l, ": add ") || strings.Contains(l, "for mana")
}

func (r *directRun) do(st rules.ScenStep) error {
	b := r.g.Board()
	r.targets, r.answers = slices.Clone(st.Targets), slices.Clone(st.Answers)
	r.logf("step %s %s", st.Op, st.Card)
	switch st.Op {
	case "mana":
		if _, err := r.priority(st.Seat, st.Op); err != nil {
			return err
		}
		r.mana(uint8(st.Seat), st.Mana)
		return nil
	case "cast", "activate", "play":
		if _, err := r.priority(st.Seat, st.Op); err != nil {
			return err
		}
		if st.Mana != "" {
			r.mana(uint8(st.Seat), st.Mana)
		}
		id, err := r.n.Resolve(st.Card)
		if err != nil {
			return err
		}
		d, err := r.priority(st.Seat, st.Op)
		if err != nil {
			return err
		}
		i := -1
		if st.Op != "play" {
			if i, err = r.pick(st, id, d); err != nil {
				return err
			}
		} else if i = slices.IndexFunc(d.Options, func(o decision.Option) bool { return o.Obj == id && o.Kind == "play_land" }); i < 0 {
			return notOffered("play %s: %s", st.Card, rules.ScenOptions(d))
		}
		if err := r.submit(d, []int{i}, st.Op); err != nil {
			return err
		}
		if st.Observe != nil {
			d := r.g.Ask()
			if d == nil || string(d.Kind) != st.Observe.Kind {
				return stepErr{DirectWrong, fmt.Sprintf("the test expects a %s question after the %s", st.Observe.Kind, st.Op)}
			}
			if st.Observe.Source != "" {
				if src, err := r.n.Resolve(st.Observe.Source); err != nil || d.Source != src {
					r.extra = append(r.extra, fmt.Sprintf("the question comes from object %d, want %s", d.Source, st.Observe.Source))
				}
			}
			r.extra = append(r.extra, rules.ScenObserve(d, st)...)
		}
		return r.untilPriority()
	case "resolve":
		for range 300 {
			if r.over() || r.g.Ask().Kind == decision.KPriority && len(b.Stack) == 0 {
				return nil
			}
			if err := r.answer(r.g.Ask()); err != nil {
				return err
			}
		}
		return cant("the stack never emptied")
	case "attack":
		for range 200 {
			if r.over() {
				break
			}
			d := r.g.Ask()
			if d.Kind == decision.KAttackers && int(d.Player) == st.Seat {
				for j, x := range st.Expect {
					if rules.ScenReadsAttackers(x) {
						bad, err := r.check(x)
						if err != nil {
							return err
						}
						r.extra = append(r.extra, bad...)
						if r.pre == nil {
							r.pre = map[int]bool{}
						}
						r.pre[j] = true
					}
				}
				defs, err := r.n.Defenders(st)
				if err != nil {
					return err
				}
				choices, err := r.n.Attack(d, st.Attackers, defs)
				if err != nil {
					return notOffered("%v", err)
				}
				if err := r.declare(d, choices, "attack"); err != nil {
					return err
				}
				return r.untilPriority()
			}
			if d.Kind == decision.KPriority && len(b.Stack) == 0 && int(b.Active) == st.Seat && b.Step > state.StepDeclareAttackers {
				break
			}
			if err := r.answer(d); err != nil {
				return err
			}
		}
		return notOffered("attack: the attackers were never asked for")
	case "block":
		for i := 0; ; i++ {
			if r.over() || i > 200 {
				return notOffered("block: the blockers were never asked for")
			}
			d := r.g.Ask()
			if d.Kind == decision.KBlockers {
				used := map[int]bool{}
				var choices []int
				for _, pair := range st.Blocks {
					bl, err := r.n.Resolve(pair[0])
					if err != nil {
						return err
					}
					at, err := r.n.Resolve(pair[1])
					if err != nil {
						return err
					}
					j := slices.IndexFunc(d.Options, func(o decision.Option) bool { return !used[o.Index] && o.Obj == bl && o.Attacker == at })
					if j < 0 {
						return notOffered("block: %s on %s: %s", pair[0], pair[1], rules.ScenOptions(d))
					}
					used[j] = true
					choices = append(choices, j)
				}
				if err := r.declare(d, choices, "block"); err != nil {
					return err
				}
				return r.untilPriority()
			}
			if err := r.answer(d); err != nil {
				return err
			}
		}
	case "pass":
		d, err := r.priority(st.Seat, st.Op)
		if err != nil {
			return err
		}
		if err := r.answer(d); err != nil {
			return err
		}
		for len(r.answers) > 0 && !r.over() && r.g.Ask().Kind != decision.KPriority {
			if err := r.answer(r.g.Ask()); err != nil {
				return err
			}
		}
		return nil
	case "pass_to":
		want, ok := state.ParseStep(st.Step)
		if st.Step != "" && !ok {
			return cant("unknown step %q", st.Step)
		}
		active, hasActive := rules.ScenSeatRef(st.Active)
		for i := range 2000 {
			if r.over() {
				return stepErr{DirectWrong, "the game ended before " + st.Step}
			}
			d := r.g.Ask()
			if st.Decision != "" && string(d.Kind) == st.Decision || st.Step != "" && i > 0 && b.Step == want && (!hasActive || b.Active == active) {
				return nil
			}
			if err := r.answer(d); err != nil {
				return err
			}
		}
		return cant("pass_to %s never reached", st.Step)
	}
	return cant("op %q", st.Op)
}

// declare submits attackers or blockers; an illegal set is taken back to none (CR 733.1), as the other runner does.
func (r *directRun) declare(d *decision.Decision, choices []int, why string) error {
	err := r.submit(d, choices, why)
	if err == nil || len(choices) == 0 {
		return err
	}
	r.logf("refused, declared none: %v", err)
	return r.submit(d, nil, why)
}

// unread reports whether w is a subtype the engine leaves out of this game.
func (r *directRun) unread(w string) bool {
	switch w {
	case "Land", "Creature", "Artifact", "Enchantment", "Planeswalker", "Instant", "Sorcery", "Battle", "Kindred", "Basic", "Legendary":
		return false
	}
	return !r.g.Reads(w)
}

// check is what an expectation finds wrong; an error is one this runner can't read.
func (r *directRun) check(x rules.ScenExpect) (bad []string, err error) {
	b := r.g.Board()
	failf := func(f string, a ...any) { bad = append(bad, fmt.Sprintf(f, a...)) }
	want := x.Want == nil || *x.Want
	if x.LookAtLibraryTop != nil || x.LookAt != nil || x.MaxHandSize != nil {
		return nil, cant("an expectation about who may look at a card, or the largest hand")
	}
	if x.Card != "" {
		id, err := r.n.Resolve(x.Card)
		if err != nil {
			return []string{err.Error()}, nil
		}
		o, f := b.Obj(id), r.g.Facts(id)
		if ts, ok := r.g.Types(id); ok {
			f.Types = ts
		}
		if x.Zone != "" && o.Zone.String() != x.Zone {
			failf("%s: zone %s, want %s", x.Card, o.Zone, x.Zone)
		}
		if got := fmt.Sprintf("%d/%d", f.Power, f.Toughness); x.PT != "" && got != x.PT {
			failf("%s: P/T %s, want %s", x.Card, got, x.PT)
		}
		if r.g.HasShroud(id) {
			f.Keywords = append(slices.Clone(f.Keywords), "Shroud")
		}
		has := func(list []string, w string) bool {
			return slices.ContainsFunc(list, func(s string) bool { return strings.EqualFold(s, w) })
		}
		for _, k := range x.Keywords {
			if !has(f.Keywords, k) {
				failf("%s: lacks keyword %q (has %q)", x.Card, k, f.Keywords)
			}
		}
		for _, k := range x.NoKeywords {
			if has(f.Keywords, k) {
				failf("%s: has keyword %q", x.Card, k)
			}
		}
		for _, k := range x.Types {
			if !has(f.Types, k) && r.unread(k) {
				r.note("no card in this game reads the type %s, so the engine doesn't keep it", k)
			} else if !has(f.Types, k) {
				failf("%s: lacks type %q (has %q)", x.Card, k, f.Types)
			}
		}
		for _, k := range x.NoTypes {
			if has(f.Types, k) {
				failf("%s: has type %q", x.Card, k)
			}
		}
		if x.Colours != nil && rules.ScenColours(f.Colors) != rules.ScenColours(*x.Colours) {
			failf("%s: colours %q, want %q", x.Card, f.Colors, *x.Colours)
		}
		if x.Tapped != nil && o.Tapped != *x.Tapped {
			failf("%s: tapped=%v, want %v", x.Card, o.Tapped, *x.Tapped)
		}
		if x.Damage != nil && o.Damage != *x.Damage {
			failf("%s: damage %d, want %d", x.Card, o.Damage, *x.Damage)
		}
		for k, n := range x.Counters {
			var got int32
			for _, c := range o.Counters {
				if strings.EqualFold(c.Kind, rules.ScenCounter(k)) {
					got += c.N
				}
			}
			if got != n {
				failf("%s: %s counters %d, want %d (has %v)", x.Card, k, got, n, o.Counters)
			}
		}
	}
	seat := func(k string) state.PlayerID {
		p, ok := rules.ScenSeatRef(k)
		if !ok || int(p) >= len(b.Players) {
			panic("bad seat " + k)
		}
		return p
	}
	for k, n := range x.Life {
		if got := b.Players[seat(k)].Life; got != n {
			failf("%s life %d, want %d", k, got, n)
		}
	}
	for _, z := range []struct {
		want map[string]int
		zone state.Zone
	}{{x.HandSize, state.ZHand}, {x.LibrarySize, state.ZLibrary}, {x.GraveyardSize, state.ZGraveyard}} {
		for k, n := range z.want {
			if got := len(b.Zone(z.zone, seat(k))); got != n {
				failf("%s %s size %d, want %d", k, z.zone, got, n)
			}
		}
	}
	for k, w := range x.Lost {
		if lost := b.Over && (b.Draw || b.Winner != seat(k)); lost != w {
			failf("%s lost=%v, want %v", k, !w, w)
		}
	}
	for k, w := range x.Pool {
		if got := rules.ScenPool(b.Players[seat(k)].Pool); got != rules.ScenPoolWant(w) {
			failf("%s pool %q, want %q", k, got, w)
		}
	}
	if x.TriggerOnStack != "" {
		id, err := r.n.Resolve(x.TriggerOnStack)
		if err != nil {
			return []string{err.Error()}, nil
		}
		found := slices.ContainsFunc(b.Stack, func(s state.ObjID) bool { o := b.Obj(s); return o.Source == id && o.Ability != nil })
		if found != want {
			failf("trigger from %s on the stack=%v, want %v", x.TriggerOnStack, found, want)
		}
	}
	if x.StackSize != nil && len(b.Stack) != *x.StackSize {
		failf("stack size %d, want %d", len(b.Stack), *x.StackSize)
	}
	d := r.g.Ask()
	if x.Offered != nil {
		id, err := r.n.Resolve(x.Offered.Card)
		if err != nil {
			return []string{err.Error()}, nil
		}
		if d == nil || d.Kind != decision.KPriority || int(d.Player) != x.Offered.Seat {
			failf("offered: p%d does not hold priority", x.Offered.Seat)
		} else {
			kind, alias := x.Offered.Kind, rules.ScenKindAlias(x.Offered.Kind)
			has := func(d *decision.Decision) bool {
				return d != nil && slices.ContainsFunc(d.Options, func(o decision.Option) bool {
					return o.Obj == id && (o.Kind == kind || kind == "activate" && o.Kind == "ability" || alias != "" && o.Kind == alias) &&
						(rules.ScenLabel(o.Label, x.Offered.Label) || x.Offered.Label == "replicate" && o.Mode == "kicked")
				})
			}
			found := has(d)
			if !found && kind == "activate" && r.manaAbility(rules.ScenStep{Ability: x.Offered.Label}, id) {
				return nil, cant("whether a mana ability is offered on its own")
			}
			if found && !want {
				// The bot's menu counts untapped lands; the test counts only the mana it floated.
				r.g.LandsTapped(uint8(d.Player), id, func() { found = has(r.g.Ask()) })
				if !found {
					r.note("%s %s: offered only because untapped lands can pay", kind, x.Offered.Card)
				}
			}
			if found != want {
				failf("%s %s %s offered=%v, want %v: %s", kind, x.Offered.Card, x.Offered.Label, found, want, rules.ScenOptions(d))
			}
		}
	}
	if x.CanBlock != nil {
		bl, err1 := r.n.Resolve(x.CanBlock.Blocker)
		at, err2 := r.n.Resolve(x.CanBlock.Attacker)
		if err1 != nil || err2 != nil {
			return []string{fmt.Sprint(err1, err2)}, nil
		}
		if d == nil || d.Kind != decision.KBlockers {
			// The kernel asks for blocks only when one is possible; in gorge's runner the question is always there.
			if want || b.Step != state.StepDeclareBlockers {
				failf("can_block: the blockers are not asked for (%s)", b.Step)
			}
		} else {
			i := slices.IndexFunc(d.Options, func(o decision.Option) bool { return o.Obj == bl && o.Attacker == at })
			if i >= 0 != want {
				failf("%s can block %s = %v, want %v", x.CanBlock.Blocker, x.CanBlock.Attacker, i >= 0, want)
			}
			if i >= 0 && x.CanBlock.MaxBlockers != nil && d.Options[i].MaxBlockers != *x.CanBlock.MaxBlockers {
				return bad, cant("a limit on the number of blockers")
			}
		}
	}
	if x.AttackRequired != nil {
		id, err := r.n.Resolve(x.AttackRequired.Attacker)
		if err != nil {
			return []string{err.Error()}, nil
		}
		if d == nil || d.Kind != decision.KAttackers {
			failf("attack_required: the attackers are not asked for")
		} else if i := slices.IndexFunc(d.Options, func(o decision.Option) bool { return o.Obj == id }); i < 0 || d.Options[i].Required != want {
			failf("%s must attack, want %v", x.AttackRequired.Attacker, want)
		}
	}
	if x.CanAttack != nil {
		id, err := r.n.Resolve(x.CanAttack.Attacker)
		var def state.ObjID
		if err == nil && x.CanAttack.Defender != "" {
			def, err = r.n.Resolve(x.CanAttack.Defender)
		}
		if err != nil {
			return []string{err.Error()}, nil
		}
		bad = append(bad, rules.ScenCanAttack(d, id, def, x, want)...)
	}
	if x.Count != nil {
		z, ok := rules.ScenZone(x.Count.Zone)
		if !ok || x.Eq == nil {
			return nil, cant("count %v", x.Count)
		}
		n := 0
		for _, id := range b.Zone(z, state.PlayerID(x.Count.Seat)) {
			o := b.Obj(id)
			if strings.Contains(strings.ToLower(r.n.ObjName(o)), strings.ToLower(x.Count.Name)) && (x.Count.Token == nil || o.IsToken == *x.Count.Token) {
				n++
			}
		}
		if n != *x.Eq {
			failf("count p%d %s %q = %d, want %d", x.Count.Seat, x.Count.Zone, x.Count.Name, n, *x.Eq)
		}
	}
	return bad, nil
}
