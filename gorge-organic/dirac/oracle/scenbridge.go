package oracle

// The scenario bridge: gorge's oracle scenarios (engine/rules/oracle_run.go,
// the oracleScenario schema: the hand Oracle-text audit and the XMage ports)
// replayed on dirac.
//
// A scenario is laid out as a scripted start (Scenario, ScenarioMatchup), the
// gorge runner plays it from that start (rules.RunOracleScenarioFromStart),
// and its answers are then replayed in lockstep: a fresh gorge side and the
// kernel, built from the same start and seed, are driven by the runner's own
// intents, and the stand-ins it applied (a mana seed, a restated player
// counter) are applied to both at the same point. The lockstep compares the
// two engines' options and position at every decision, so a scenario that
// agrees took dirac through exactly the position, choices and outcome the
// runner checked its expectations against.
//
// Verdicts:
//   - agree: the replay ran to the end with no difference, and rebuilt the
//     runner's game exactly. dirac then passes the scenario exactly when gorge
//     does (GorgeFails).
//   - dirac-diverges: the lockstep found a difference (options, position,
//     decision, terminal) or the kernel panicked.
//   - dirac-refuses: the table does not play a card the scenario names (not
//     lowered, refused by name) or the kernel stopped at a rule it does not
//     model. Never a failure: dirac does not claim the card.
//   - harness: the bridge cannot express the scenario (a setup field or op
//     with no start or stand-in, a recorded answer the canonical surface has
//     no action for) or the runner itself failed. Never a card verdict.

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/rules"
)

// Bridge verdicts.
const (
	BridgeAgree    = "agree"
	BridgeDiverges = "dirac-diverges"
	BridgeRefuses  = "dirac-refuses"
	BridgeHarness  = "harness"
)

// BridgeCase is one scenario of an oracle file.
type BridgeCase struct {
	File string // the file it came from
	Card string // the file's card ("" for an XMage port file)
	Name string // the scenario's name
	// KnownBug is the file's known_bug note: gorge is known to fail it.
	KnownBug string
	// Fixture is the runner's XMage-fixture mode (the XMage ports).
	Fixture bool
	Raw     []byte // the scenario object, without the corpus-only fields
	names   []string
}

// ID is the case's stable name: file, then scenario.
func (bc *BridgeCase) ID() string { return bc.File + "#" + bc.Name }

// Names is every card name the scenario's setup names.
func (bc *BridgeCase) Names() []string { return bc.names }

// bridgeSeat is the part of an oracle seat the start lays out; the rest is
// read by the runner (player_counters) or refused by it.
type bridgeSeat struct {
	Hand        []string `json:"hand"`
	Battlefield []string `json:"battlefield"`
	BackFace    []string `json:"back_face"`
	Tapped      []string `json:"tapped"`
	Graveyard   []string `json:"graveyard"`
	Exile       []string `json:"exile"`
	Library     []string `json:"library"`
	LibraryTop  []string `json:"library_top"`
	// LibraryExact: the deck's filler starts in exile, not in the library.
	LibraryExact bool                        `json:"library_exact"`
	Counters     map[string]map[string]int32 `json:"counters"`
	Life         *int32                      `json:"life"`
	Attached     []ScenarioAttach            `json:"attached"`
}

// LoadBridgeFile reads an oracle scenario file (an oracle/<family>/<card>.json
// or an XMage port file) as bridge cases. fixture is the runner mode its
// corpus plays in.
func LoadBridgeFile(path string, fixture bool) ([]BridgeCase, error) {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var f struct {
		Card      string            `json:"card"`
		Scenarios []json.RawMessage `json:"scenarios"`
	}
	if err := json.Unmarshal(b, &f); err != nil {
		return nil, fmt.Errorf("%s: %w", path, err)
	}
	var out []BridgeCase
	for i, raw := range f.Scenarios {
		var m map[string]json.RawMessage
		if err := json.Unmarshal(raw, &m); err != nil {
			return nil, fmt.Errorf("%s scenario %d: %w", path, i, err)
		}
		bc := BridgeCase{File: path, Card: f.Card, Fixture: fixture}
		_ = json.Unmarshal(m["name"], &bc.Name)
		_ = json.Unmarshal(m["known_bug"], &bc.KnownBug)
		delete(m, "known_bug")
		delete(m, "xmage")
		if bc.Raw, err = json.Marshal(m); err != nil {
			return nil, err
		}
		var setup map[string]bridgeSeat
		_ = json.Unmarshal(m["setup"], &setup)
		for _, key := range scenarioSortedKeys(setup) {
			s := setup[key]
			for _, l := range [][]string{s.Hand, s.Battlefield, s.Graveyard, s.Exile, s.Library, s.LibraryTop} {
				for _, n := range l {
					if !slices.Contains(bc.names, n) {
						bc.names = append(bc.names, n)
					}
				}
			}
			for _, a := range s.Attached {
				if !slices.Contains(bc.names, a.Card) {
					bc.names = append(bc.names, a.Card)
				}
			}
		}
		out = append(out, bc)
	}
	return out, nil
}

// BridgeConfig is how a bridge run plays.
type BridgeConfig struct {
	// Autopay plays the kernel's autopay surface; false is the full surface,
	// where every payment decision is posed, as the runner answers them.
	Autopay bool
	// Seed is the run seed; the game plays the first seed at or past it whose
	// toss starts seat 0, as the runner requires.
	Seed uint64
	// Coverage, when set, collects the kernel ability keys and branches the
	// replay reached (WithCoverage); the caller merges them.
	Coverage **Coverage
	// Arm, when set, adds a check to the replay (BotMenuCheck).
	Arm func(rc RunConfig, seed uint64) RunConfig
}

// BridgeResult is one case's outcome.
type BridgeResult struct {
	Case    string   `json:"case"`
	Verdict string   `json:"verdict"`
	Detail  string   `json:"detail,omitempty"`
	Cards   []string `json:"cards,omitempty"` // dirac-refuses: the cards the table does not play
	// GorgeFails are the scenario's expectation failures on the bridge's
	// gorge run (from the start). With agree, dirac fails exactly these too.
	GorgeFails []string `json:"gorge_fails,omitempty"`
	// GorgeRan: the runner played the scenario from the start (GorgeFails is
	// its verdict). GorgeOrigFails is the runner's own audit-mode verdict
	// (setup by events, rules.RunOracleAuditScenarioJSON), for comparison.
	GorgeRan       bool     `json:"gorge_ran"`
	GorgeOrigFails []string `json:"gorge_orig_fails,omitempty"`
	KnownBug       string   `json:"known_bug,omitempty"`
	Decisions      int      `json:"decisions"`
	Intents        int      `json:"intents"`
	StandIns       int      `json:"stand_ins,omitempty"`
}

// DiracPasses reports whether dirac met the scenario's expectations: it
// agreed with gorge, and gorge met them.
func (r *BridgeResult) DiracPasses() bool { return r.Verdict == BridgeAgree && len(r.GorgeFails) == 0 }

// BridgeScenario lays bc out as a scripted start. focus is the card whose
// colours the basics filler takes ("" = the case's card, else its first
// named card).
func BridgeScenario(bc *BridgeCase) (*Scenario, error) {
	var sc struct {
		Setup map[string]bridgeSeat `json:"setup"`
	}
	if err := json.Unmarshal(bc.Raw, &sc); err != nil {
		return nil, err
	}
	out := &Scenario{Format: scenarioFormat, Focus: bc.Card, Players: 2, Game: "constructed", Turn: 1, Phase: "main1",
		MaxTurns: 100, Filler: "basics", Opponent: "passive", Seats: map[string]ScenarioSeat{}}
	if out.Focus == "" && len(bc.names) > 0 {
		out.Focus = bc.names[0]
	}
	if out.Focus == "" {
		out.Focus = "Wastes"
	}
	for _, key := range scenarioSortedKeys(sc.Setup) {
		s := sc.Setup[key]
		if s.LibraryExact {
			named := len(s.Hand) + len(s.Battlefield) + len(s.Graveyard) + len(s.Exile) + len(s.Library) + len(s.LibraryTop)
			for ; named < scenarioDeckSize; named++ {
				s.Exile = append(s.Exile, "Wastes")
			}
		}
		out.Seats[key] = ScenarioSeat{Hand: s.Hand, Battlefield: s.Battlefield, BackFace: s.BackFace, Tapped: s.Tapped,
			Graveyard: s.Graveyard, Exile: s.Exile, Library: s.Library, LibraryTop: s.LibraryTop,
			Counters: s.Counters, Life: s.Life, Attached: s.Attached}
	}
	return out, nil
}

// BridgeTable is the kernel table a case plays: the set that holds its cards.
type BridgeTable func(names []string) (cardset.Set, error)

// RunBridge plays one case. c is a full corpus (OpenCorpus), table the set
// its cards play from.
func (c *Corpus) RunBridge(bc *BridgeCase, table BridgeTable, bcfg BridgeConfig) (res BridgeResult) {
	res = BridgeResult{Case: bc.ID(), KnownBug: bc.KnownBug}
	harness := func(format string, a ...any) BridgeResult {
		res.Verdict, res.Detail = BridgeHarness, fmt.Sprintf(format, a...)
		return res
	}
	if orig, err := rules.RunOracleAuditScenarioJSON(c.Reg, bc.Raw, bc.Fixture); err == nil {
		res.GorgeOrigFails = orig.Fails
	} else {
		res.GorgeOrigFails = []string{err.Error()}
	}
	why, err := rules.OracleScenarioStartFields(bc.Raw)
	if err != nil {
		return harness("scenario: %v", err)
	}
	if why != "" {
		return harness("no start for: %s", why)
	}
	sc, err := BridgeScenario(bc)
	if err != nil {
		return harness("layout: %v", err)
	}
	m, err := c.ScenarioMatchup(sc, 0)
	if err != nil {
		return harness("start: %v", err)
	}
	seed := rules.SeedForStarter(bcfg.Seed, 2, 0)
	rcfg := m.Config(seed)
	run, err := rules.RunOracleScenarioFromStart(c.Reg, bc.Raw, rcfg, bc.Fixture)
	if err != nil {
		return harness("runner: %v", err)
	}
	if run.Unsupported != "" {
		return harness("no start for: %s", run.Unsupported)
	}
	res.GorgeFails, res.GorgeRan = run.Fails, true
	runnerHarness := ""
	for _, f := range run.Fails {
		if strings.HasPrefix(f, "harness:") || strings.Contains(f, ": harness: ") {
			runnerHarness = f
			break
		}
	}
	if run.Engine == nil {
		return harness("gorge runner built no game")
	}
	// The table: every deck card, in the set's spelling.
	var deckNames []string
	for s := 0; s < m.NSeat(); s++ {
		for _, cd := range m.SeatDeck(s) {
			if n := cd.Faces[0].Name; !slices.Contains(deckNames, n) {
				deckNames = append(deckNames, n)
			}
		}
	}
	set, err := table(deckNames)
	if err != nil {
		return harness("table: %v", err)
	}
	tbl, err := bridgeTable(set, c.Reg, m)
	if err != nil {
		var re *cardset.RefusedError
		if errors.As(err, &re) {
			res.Verdict, res.Cards = BridgeRefuses, []string{re.Card}
			res.Detail = fmt.Sprintf("%s: %s (%s)", re.Card, re.Status, re.Reason)
			for _, n := range deckNames {
				if i, ok := set.Lookup(n); ok && i < set.NumCards() && set.Status(i) != cardset.StatusSupported && set.Status(i) != cardset.StatusUnverified && n != re.Card {
					res.Cards = append(res.Cards, n)
				}
			}
			return res
		}
		return harness("matchup table: %v", err)
	}
	if runnerHarness != "" {
		// gorge could not play the scenario's script from the start (a
		// step's play not offered, say): nothing to replay on dirac.
		return harness("gorge runner: %s", runnerHarness)
	}
	rec := run.Engine.L.Intents
	res.Intents, res.StandIns = len(rec), len(run.StandIns)

	cfg := Config{GorgeAutopaySurface: bcfg.Autopay, ArrangeRestOrder: true, PriorityManaAsk: true}
	rc := RunConfig{Config: cfg, MaxTurns: 1 << 20, MaxDecisions: 1 << 20}
	if bcfg.Coverage != nil {
		rc = WithCoverage(rc, m, bcfg.Coverage)
	}
	if bcfg.Arm != nil {
		rc = bcfg.Arm(rc, seed)
	}
	g, err := NewGorgeSide(m, seed, rc.Config, nil)
	if err != nil {
		return harness("gorge side: %v", err)
	}
	k, err := SetSide(set, tbl, rc.Config)(m, seed)
	if err != nil {
		return harness("kernel side: %v", err)
	}
	defer CloseSide(k)
	rp := &bridgeReplay{rec: rec, si: run.StandIns}
	g.PreStep = rp.preStep
	SetPreDecide(k, rp.kernelPre)
	rc.Stop = rp.stop
	out := LockstepLed(m, seed, g, k, PolicyFunc(rp.pick), rc)
	res.Decisions = out.Decisions
	switch {
	case rp.err != "":
		return harness("replay: %s", rp.err)
	case out.Div != nil:
		switch out.Div.What {
		case "gorge", "policy":
			return harness("replay: %s", out.Div.String())
		}
		if out.Div.What == "projection" && out.Div.At == 0 {
			// The first comparison, before any answer: the two starts differ
			// (design section 3, class setup), a harness result, never the card's.
			return harness("start: the two engines' starts differ: %s %s", out.Div.Field, strings.Join(out.Div.Diff[:min(len(out.Div.Diff), 4)], "; "))
		}
		res.Verdict, res.Detail = BridgeDiverges, out.Div.String()
		if len(out.Div.RefOptions)+len(out.Div.KerOptions) > 0 {
			res.Detail += fmt.Sprintf(" | gorge %v | dirac %v", out.Div.RefOptions, out.Div.KerOptions)
		}
		if len(out.Div.Diff) > 0 {
			res.Detail += " | " + strings.Join(out.Div.Diff[:min(len(out.Div.Diff), 6)], "; ")
		}
		return res
	case strings.HasPrefix(out.Stall, KernelStallPrefix) && out.StallUnmodelled:
		res.Verdict, res.Detail = BridgeRefuses, "kernel stopped: "+out.Stall
		return res
	case out.Stall != StopStall:
		if len(g.E.L.Intents) >= len(rec) && rp.next >= len(rp.si) && (out.Over || out.Stall == "") {
			break // the game ended on the script's last answer
		}
		return harness("replay ended early (stall %q, over %v) after %d of %d answers", out.Stall, out.Over, len(g.E.L.Intents), len(rec))
	}
	if d := rules.OracleBridgeDiff(run.Engine, g.E); d != "" {
		return harness("the replay rebuilt a different game: %s", firstLines(d, 4))
	}
	res.Verdict = BridgeAgree
	return res
}

func firstLines(s string, n int) string {
	ls := strings.Split(strings.TrimSpace(s), "\n")
	return strings.Join(ls[:min(n, len(ls))], " / ")
}

// bridgeTable is the kernel table over m's decks: one entry a card name, in
// the set's spelling (kfuzz scenarioTable's build).
func bridgeTable(set cardset.Set, reg *cards.Registry, m *Matchup) (*kop.Table, error) {
	es := make([][]cardset.Entry, m.NSeat())
	for s := range es {
		var names []string
		for _, cd := range m.SeatDeck(s) {
			names = append(names, cd.Faces[0].Name)
		}
		for _, e := range ReproEntries(reg, set, names) {
			i := slices.IndexFunc(es[s], func(x cardset.Entry) bool { return x.Name == e.Name })
			if i < 0 {
				es[s] = append(es[s], cardset.Entry{Name: e.Name})
				i = len(es[s]) - 1
			}
			es[s][i].Count += e.Count
		}
	}
	tbl, _, _, err := set.Matchup(es[0], es[1])
	return tbl, err
}

// bridgeReplay drives the lockstep with the runner's recorded answers.
type bridgeReplay struct {
	rec     []decision.Intent
	si      []rules.OracleStandIn
	next    int                   // the next stand-in
	kq      []rules.OracleStandIn // applied to gorge, due on the kernel (kernelPre)
	checked int                   // the gorge side's intents already matched against rec
	err     string
}

// preStep applies every stand-in due at the gorge side's answer count to
// gorge, before the gorge side reads its pending decision, and queues it for
// the kernel, which takes it at the next decision it reaches (kernelPre).
func (rp *bridgeReplay) preStep(g *GorgeSide) {
	rp.verify(g)
	for rp.err == "" && rp.next < len(rp.si) && rp.si[rp.next].AtIntent == len(g.E.L.Intents) {
		si := rp.si[rp.next]
		rp.next++
		if err := g.E.ApplyOracleStandIn(si); err != nil {
			rp.err = fmt.Sprintf("stand-in %d on gorge: %v", rp.next-1, err)
			return
		}
		rp.kq = append(rp.kq, si)
		g.fr, g.dirty = nil, true
	}
}

// kernelPre applies the queued stand-ins to the kernel at the first decision
// it reaches after gorge took them: the decision gorge applied them at. The
// gorge side steps first, so from preStep the kernel would still be short of
// it (a step change still to come empties a seeded pool; a lone pass would
// be elided before the seed made a cast legal).
func (rp *bridgeReplay) kernelPre(s *dirac.State) bool {
	if len(rp.kq) == 0 {
		return false
	}
	for _, si := range rp.kq {
		switch {
		case si.Counter == "":
			for _, ch := range si.Mana {
				s.StandInMana(uint8(si.Seat), strings.IndexRune("WUBRGC", ch), 1)
			}
		case !s.StandInPlayerCounter(uint8(si.Seat), si.Counter, si.N):
			if rp.err == "" {
				rp.err = fmt.Sprintf("stand-in: the kernel keeps no %s player counter", si.Counter)
			}
		}
	}
	rp.kq = rp.kq[:0]
	return true
}

// verify checks the gorge side's answers so far against the recording: an
// answer the side gave itself (a payment window it answers internally) that
// differs from the runner's is a surface the bridge cannot replay.
func (rp *bridgeReplay) verify(g *GorgeSide) {
	got := g.E.L.Intents
	for ; rp.err == "" && rp.checked < len(got); rp.checked++ {
		i := rp.checked
		if i >= len(rp.rec) {
			rp.err = fmt.Sprintf("the gorge side answered past the recording (answer %d)", i)
			return
		}
		if !sameIntent(got[i], rp.rec[i]) {
			rp.err = fmt.Sprintf("answer %d: the replay gave %s, the runner %s", i, intentString(got[i]), intentString(rp.rec[i]))
		}
	}
}

func sameIntent(a, b decision.Intent) bool {
	if a.Seq != b.Seq || a.Player != b.Player || !slices.Equal(a.Choices, b.Choices) || !slices.Equal(a.Rest, b.Rest) {
		return false
	}
	if (a.Payment == nil) != (b.Payment == nil) || (a.Announce == nil) != (b.Announce == nil) {
		return false
	}
	if a.Payment != nil && a.Payment.ActionID != b.Payment.ActionID {
		return false
	}
	if a.Announce != nil && a.Announce.ActionID != b.Announce.ActionID {
		return false
	}
	return true
}

func intentString(in decision.Intent) string {
	var b bytes.Buffer
	fmt.Fprintf(&b, "seq %d p%d choices %v", in.Seq, in.Player, in.Choices)
	if len(in.Rest) > 0 {
		fmt.Fprintf(&b, " rest %v", in.Rest)
	}
	if in.Payment != nil {
		fmt.Fprintf(&b, " payment %s", in.Payment.ActionID)
	}
	if in.Announce != nil {
		fmt.Fprintf(&b, " announce %s", in.Announce.ActionID)
	}
	return b.String()
}

// stop ends the replay once the recording is spent (and every stand-in
// applied), or at a replay error.
func (rp *bridgeReplay) stop(c *PickCtx) bool {
	if c.G != nil {
		rp.verify(c.G)
	}
	if rp.err != "" {
		return true
	}
	return c.G != nil && len(c.G.E.L.Intents) >= len(rp.rec) && rp.next >= len(rp.si)
}

// pick is the canonical action continuing the runner's next answer.
func (rp *bridgeReplay) pick(c *PickCtx) Canon {
	g := c.G
	fail := func(format string, a ...any) Canon {
		rp.err = fmt.Sprintf(format, a...)
		panic(bridgeStop{})
	}
	n := len(g.E.L.Intents)
	if n >= len(rp.rec) {
		return fail("a decision past the recording's %d answers", len(rp.rec))
	}
	d := g.E.Pending()
	rp.rec[n] = poolPaidIntent(g, d, rp.rec[n])
	in := rp.rec[n]
	fr := g.fr
	if d == nil || fr == nil || d.Seq != in.Seq {
		return fail("answer %d: the replay's pending decision is not the runner's (%s)", n, intentString(in))
	}
	var a Canon
	var ok bool
	switch {
	case fr.dk == DPriority || !fr.multi:
		a, ok = g.CanonOfIntent(in)
		if !ok && len(in.Choices) == 0 && in.Payment == nil {
			a, ok = g.CanonDone()
		}
	case fr.resting:
		if len(fr.rest) < len(in.Rest) {
			a, ok = g.CanonOfOption(in.Rest[len(fr.rest)])
		}
	case len(fr.chosen) < len(in.Choices):
		a, ok = g.CanonOfOption(in.Choices[len(fr.chosen)])
	default:
		a, ok = g.CanonDone()
	}
	if !ok || !slices.Contains(c.D.Options, a) {
		what := ""
		if in.Payment == nil && len(in.Choices) == 1 && in.Choices[0] >= 0 && in.Choices[0] < len(d.Options) {
			o := d.Options[in.Choices[0]]
			what = fmt.Sprintf(" %s %q", o.Kind, o.Label)
		}
		return fail("answer %d (%s, %s%s): the canonical surface offers no action for it (options %v)", n, d.Kind, intentString(in), what, actionStrings(c.D.Options))
	}
	return a
}

// poolPaidIntent is a payment intent whose plan activates nothing as the choice
// of the option it pays for, when the frame offers only that option: a cast off
// the top of the library that the floating mana already pays
// (libraryMayPlayLowersFirst). The two are one play. Any other intent is
// returned as it is.
func poolPaidIntent(g *GorgeSide, d *decision.Decision, in decision.Intent) decision.Intent {
	if d == nil || in.Payment == nil || len(in.Payment.Plan.Activations) != 0 {
		return in
	}
	if _, ok := g.CanonOfPayment(in.Payment.ActionID); ok {
		return in
	}
	for i := range d.PaymentActions {
		if pa := &d.PaymentActions[i]; pa.ID == in.Payment.ActionID && pa.BaseOptionIndex != nil {
			in.Payment, in.Choices = nil, []int{*pa.BaseOptionIndex}
			break
		}
	}
	return in
}

// bridgeStop is the pick's panic when the recording cannot continue; the
// lockstep recovers it as a policy divergence and rp.err names it.
type bridgeStop struct{}
