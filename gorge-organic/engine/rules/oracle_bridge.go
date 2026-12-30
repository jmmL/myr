package rules

// The dirac scenario bridge's half of the oracle runner (dirac/oracle/scenbridge.go).
//
// An oracle scenario normally builds its position with logged setup events on
// a game New never saw, so only gorge can play it: dirac has no way to rebuild
// that position. The bridge runs the same scenario from a scripted start
// instead (Config.Start, applied inside genesis, which dirac's InitNStart
// mirrors): the runner binds its refs to the objects the start placed and
// then plays the scenario's steps exactly as it always does. Everything it
// does after genesis is then either an answer (an Intent in the log) or one
// of the stand-ins recorded here (a mana seed, a restated player counter),
// which the bridge re-applies to both engines at the same point. Replaying
// the intents and stand-ins on a fresh New(cfg) rebuilds the runner's game,
// and a dirac kernel built from the same start follows it in lockstep.
//
// A scenario the start cannot express (commander, sideboard, tokens, a setup
// speed, tapped_after_untap, coin flips, die rolls) or whose steps
// use an outside effect dirac has no stand-in for (move, life, attach) is a
// harness result, never a card verdict.

import (
	"fmt"
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// OracleStandIn is one outside effect a bridged run applied between answers:
// AtIntent answers had been submitted when it was applied. With Counter set it
// restates Seat's player counter of that kind to N (setup player_counters);
// otherwise it adds the Mana symbols (WUBRGC, possibly none) to Seat's pool
// (the "mana" op, a cast step's mana).
type OracleStandIn struct {
	AtIntent int    `json:"at_intent"`
	Seat     int    `json:"seat"`
	Mana     string `json:"mana,omitempty"`
	Counter  string `json:"counter,omitempty"`
	N        int32  `json:"n,omitempty"`
	// Setup marks a setup mana seed (a seat's setup "mana"): added as the
	// drive enters the scenario turn's first main phase, with no fresh
	// priority grant, as build seeds it.
	Setup bool `json:"setup,omitempty"`
}

// OracleBridgeResult is one bridged scenario run.
type OracleBridgeResult struct {
	// Fails are the runner's mismatches against the scenario's expectations
	// on this run (nil = pass). A fail starting "harness:" is the runner's own.
	Fails      []string
	Transcript []string
	// Unsupported is why the bridge cannot run the scenario at all ("" = it ran).
	Unsupported string
	// Engine is the finished game (nil when the run never built one).
	Engine *Engine
	// StandIns are the outside effects the run applied, in order.
	StandIns []OracleStandIn
}

// oracleBridge is a bridged run's state: the Config its game is built from
// and the stand-ins it records.
type oracleBridge struct {
	cfg      Config
	standIns []OracleStandIn
}

// OracleScenarioStartFields reports the setup fields and steps of one oracle
// scenario object that a scripted start cannot express ("" = none): the
// bridge's refusal, checked before a game is built.
func OracleScenarioStartFields(raw []byte) (string, error) {
	sc, err := decodeOracleScenario(raw)
	if err != nil {
		return "", err
	}
	return oracleBridgeUnsupported(sc), nil
}

func oracleBridgeUnsupported(sc oracleScenario) string {
	var why []string
	if sc.Players > 2 {
		why = append(why, fmt.Sprintf("players %d", sc.Players))
	}
	if sc.Format != "" && oracleFormatCodes.Code(sc.Format) != oracleFormatConstructed {
		why = append(why, "format "+sc.Format)
	}
	if len(sc.CoinFlips) > 0 {
		why = append(why, "coin_flips")
	}
	if len(sc.DieRolls) > 0 {
		why = append(why, "die_rolls")
	}
	for _, key := range []string{"p0", "p1"} {
		s := sc.Setup[key]
		for _, f := range []struct {
			name string
			set  bool
		}{
			{"command", len(s.Command) > 0}, {"commanders", len(s.Commanders) > 0},
			{"commander_casts", len(s.CommanderCasts) > 0}, {"commander_damage", len(s.CommanderDamage) > 0},
			{"sideboard", len(s.Sideboard) > 0}, {"tokens", len(s.Tokens) > 0},
			{"speed", s.Speed != 0}, {"tapped_after_untap", len(s.TappedAfterUntap) > 0},
		} {
			if f.set {
				why = append(why, key+" setup "+f.name)
			}
		}
	}
	for i, st := range sc.Steps {
		switch oracleOpCodes.Code(st.Op) {
		case oracleOpMove, oracleOpLife, oracleOpAttach:
			why = append(why, fmt.Sprintf("step %d op %s", i, st.Op))
		}
	}
	return strings.Join(why, ", ")
}

// RunOracleScenarioFromStart plays one oracle scenario object on a game built
// by New(cfg): cfg.Start must place exactly the scenario's setup (the bridge
// builds both from one layout), seat 0 must start, and cfg.Mulligans must be 0.
// fixture is RunOracleAuditScenarioJSON's: true for the XMage-ported
// scenarios. Setup triggers never fire here (the start drops them, CR 302.6
// SetupSettled), as in fixture mode.
func RunOracleScenarioFromStart(reg *cards.Registry, raw []byte, cfg Config, fixture bool) (OracleBridgeResult, error) {
	sc, err := decodeOracleScenario(raw)
	if err != nil {
		return OracleBridgeResult{}, err
	}
	if why := oracleBridgeUnsupported(sc); why != "" {
		return OracleBridgeResult{Unsupported: why}, nil
	}
	if cfg.Start == nil {
		return OracleBridgeResult{}, fmt.Errorf("oracle bridge: the config has no start")
	}
	sc.xmageFixture = fixture
	sc.bridge = &oracleBridge{cfg: cfg}
	fails, transcript, run := runOracleScenario(reg, sc)
	res := OracleBridgeResult{Fails: fails, Transcript: transcript, StandIns: sc.bridge.standIns}
	if run != nil {
		res.Engine = run.e
	}
	return res, nil
}

// ApplyOracleStandIn applies si to e exactly as the bridged run applied it.
func (e *Engine) ApplyOracleStandIn(si OracleStandIn) error {
	seat := state.PlayerID(si.Seat)
	if si.Counter == "" && si.Setup {
		for _, c := range si.Mana {
			if !strings.ContainsRune("WUBRGC", c) {
				return harnessf("mana: bad symbol %q", c)
			}
			e.emit(events.Event{Kind: events.ManaAdd, Player: seat, Counter: string(c), Amount: 1})
		}
		return nil
	}
	if si.Counter == "" {
		return oracleSeedMana(e, seat, si.Mana) // an empty seed still re-grants priority, as the op does
	}
	if d := si.N - e.G.Players[si.Seat].Counter(si.Counter); d != 0 {
		e.emit(events.Event{Kind: events.PlayerCounterChange, Player: seat, Counter: si.Counter, Amount: d})
	}
	return nil
}

// OracleBridgeDiff is every difference between two finished games' state
// ("" = identical): the bridge's check that its replay rebuilt the run.
func OracleBridgeDiff(a, b *Engine) string { return gameStateDiff(a.G, b.G) }

// oracleSeedMana is the mana stand-in: symbols into seat's pool while seat
// holds priority, then a fresh priority grant over the new pool.
func oracleSeedMana(e *Engine, seat state.PlayerID, mana string) error {
	d := e.Pending()
	if d == nil || d.Kind != decision.KPriority || d.Player != seat {
		return harnessf("mana: p%d does not hold priority", seat)
	}
	for _, c := range mana {
		if !strings.ContainsRune("WUBRGC", c) {
			return harnessf("mana: bad symbol %q", c)
		}
	}
	before := e.Pending()
	for _, c := range mana {
		e.emit(events.Event{Kind: events.ManaAdd, Player: seat, Counter: string(c), Amount: 1})
	}
	e.priorityRound()
	regrantStalePriority(e, pendingSeq(before))
	return nil
}

// bridgeStandIn records si against the run's log and applies it.
func (r *oracleRun) bridgeStandIn(si OracleStandIn) error {
	si.AtIntent = len(r.e.L.Intents)
	r.bridge.standIns = append(r.bridge.standIns, si)
	return r.e.ApplyOracleStandIn(si)
}

// buildBridge is build for a bridged run: the start already placed the
// setup, so it binds the refs and drives to the scenario turn's first main
// phase. Placement order (and so a ref's #n) is collectSetupDecks's.
func (r *oracleRun) buildBridge(sc oracleScenario) error {
	turn := 1
	if sc.Turn != nil {
		turn = *sc.Turn
	}
	if turn < 1 || turn > 100 {
		return harnessf("invalid scenario turn %d (want 1..100)", turn)
	}
	cfg := r.bridge.cfg
	r.cfg = cfg
	e := New(cfg)
	r.e = e
	r.dieRolls.ctx = &e.resolutionCtx
	r.dieRolls.log = &e.L
	e.dieRollOverride = r.dieRolls.draw
	if e.G.StartingPlayer != 0 {
		return harnessf("seat 0 does not start (seed %d)", cfg.Seed)
	}
	for p := range len(cfg.Decks) {
		pid := state.PlayerID(p)
		s := sc.Setup[fmt.Sprintf("p%d", p)]
		bound := map[state.ObjID]bool{}
		counts := map[string]int{}
		for _, z := range []struct {
			names []string
			zone  state.Zone
		}{{s.Battlefield, state.ZBattlefield}, {s.Hand, state.ZHand}, {s.Graveyard, state.ZGraveyard},
			{s.Library, state.ZLibrary}, {s.Exile, state.ZExile}, {s.LibraryTop, state.ZLibrary}} {
			for _, name := range z.names {
				var id state.ObjID
				for _, cand := range e.G.Zone(z.zone, pid) {
					if o := e.G.Obj(cand); !bound[cand] && (cards.NormalizeName(r.objName(o)) == cards.NormalizeName(name) || o.FaceIdx == 1 && slices.Contains(s.BackFace, name) && cards.NormalizeName(o.Card.Faces[0].Name) == cards.NormalizeName(strings.Split(name, " // ")[0])) {
						id = cand
						break
					}
				}
				if id == 0 {
					return harnessf("setup: p%d's %q is not in its zone after the start", p, name)
				}
				bound[id] = true
				counts[name]++
				ref := fmt.Sprintf("p%d:%s", p, name)
				if counts[name] > 1 {
					ref = fmt.Sprintf("%s#%d", ref, counts[name])
				}
				r.refs[ref] = id
				if z.zone == state.ZBattlefield {
					r.exactRefs[ref] = true
				}
			}
		}
	}
	e.Advance()
	r.answers = append([]oracleAnswer(nil), sc.SetupAnswers...)
	targetTurn := int32(turn)
	seeded := false
	for i := 0; i < 400*turn; i++ {
		if !seeded && e.G.Turn == targetTurn && e.G.Step == state.StepMain1 {
			seeded = true
			for p := range len(cfg.Decks) {
				if m := sc.Setup[fmt.Sprintf("p%d", p)].Mana; m != "" {
					if err := r.bridgeStandIn(OracleStandIn{Seat: p, Mana: m, Setup: true}); err != nil {
						return err
					}
				}
			}
			for p := range len(cfg.Decks) {
				for _, pc := range sc.Setup[fmt.Sprintf("p%d", p)].PlayerCounters {
					if pc.N != e.G.Players[p].Counter(pc.Kind) {
						if err := r.bridgeStandIn(OracleStandIn{Seat: p, Counter: pc.Kind, N: pc.N}); err != nil {
							return err
						}
					}
				}
			}
		}
		d := e.Pending()
		if d == nil || e.G.Over {
			return harnessf("game stopped during setup")
		}
		if d.Kind == decision.KPriority && e.G.Step == state.StepMain1 && e.G.Turn == targetTurn &&
			(len(e.G.Stack) == 0 || sc.xmageFixture) {
			r.recordFlips(-1)
			r.logf("setup done (bridge): turn %d %s, stack %d", e.G.Turn, e.G.Step, len(e.G.Stack))
			e.setupEntryDrops = nil
			return nil
		}
		if err := r.answer(d, "setup"); err != nil {
			return err
		}
	}
	return harnessf("setup never reached turn %d main1", turn)
}

// bridgeIntent is the intent a priority pick submits. A bridged run plays an
// offered option the planner also prices (a PaymentAction based on it) as
// that planned payment, Plans[0]: the canonical surface both bridged engines
// share has only the planned route for it (dirac/oracle GorgeSide's prPlan),
// so a manual payment there could not be replayed.
func (r *oracleRun) bridgeIntent(d *decision.Decision, choices []int) decision.Intent {
	in := decision.Intent{Seq: d.Seq, Player: d.Player, Choices: choices}
	if r.bridge == nil || d.Kind != decision.KPriority || len(choices) != 1 {
		return in
	}
	for _, pa := range r.e.EnsurePaymentActions() {
		if pa.BaseOptionIndex != nil && *pa.BaseOptionIndex == choices[0] && len(pa.Plans) > 0 {
			return decision.Intent{Seq: d.Seq, Player: d.Player,
				Payment: &decision.PaymentSelection{ActionID: pa.ID, Plan: decision.ClonePaymentPlan(pa.Plans[0])}}
		}
	}
	return in
}
