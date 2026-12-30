package oracle

// Offer probes: is a play offered to a player who still has to tap lands for
// it? An oracle scenario's cast step floats its mana first, so a play both
// engines leave out until the mana floats passes every scenario; the bots
// can't float mana, so to them it does not exist. A probe lays out a scenario
// start with nothing in the pool, passes to a step, and reads the priority
// menu of gorge, of dirac as the lockstep configures it, and of dirac as the
// bots play it (dirac.PlayConfig, dirac.PlayAllConfig).

import (
	"encoding/json"
	"fmt"
	"os"
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/canon"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/engine/rules"
	"github.com/adams-shaun/gorge/engine/state"
)

// OfferWant is one menu line a probe asks about.
type OfferWant struct {
	Kind string `json:"kind"` // cast, activate or play
	Card string `json:"card"` // "p0:Name", the first placement of that name
	Mode *int   `json:"mode,omitempty"`
	Want bool   `json:"want"`
}

// OfferProbe is one probe.
type OfferProbe struct {
	Name   string          `json:"name"`
	Why    string          `json:"why"`
	Setup  json.RawMessage `json:"setup"`
	Seat   uint8           `json:"seat"`             // whose menu
	Active uint8           `json:"active,omitempty"` // whose turn
	Step   string          `json:"step,omitempty"`   // default main1
	Offers []OfferWant     `json:"offers"`
}

// OfferFile is one card's probes.
type OfferFile struct {
	Card   string       `json:"card"`
	Family string       `json:"family"`
	Probes []OfferProbe `json:"probes"`
}

// LoadOfferFile reads one probe file.
func LoadOfferFile(path string) (*OfferFile, error) {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var f OfferFile
	dec := json.NewDecoder(strings.NewReader(string(b)))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&f); err != nil {
		return nil, fmt.Errorf("%s: %w", path, err)
	}
	return &f, nil
}

// OfferSides are the menus a probe reads, in report order.
var OfferSides = []string{"gorge", "dirac", "dirac-play", "dirac-playall"}

// OfferResult is one probe's outcome: a line per mismatch, and each side's
// menu lines about the asked cards.
type OfferResult struct {
	Fails []string
	Menus map[string][]string
	Err   error
}

// ProbeOffers runs one probe of f.
func (c *Corpus) ProbeOffers(f *OfferFile, pr *OfferProbe, table BridgeTable) (res OfferResult) {
	res.Menus = map[string][]string{}
	fail := func(err error) OfferResult { res.Err = err; return res }
	raw, _ := json.Marshal(map[string]any{"setup": pr.Setup})
	sc, err := BridgeScenario(&BridgeCase{Card: f.Card, Name: pr.Name, Raw: raw})
	if err != nil {
		return fail(err)
	}
	sc.Active = int(pr.Active)
	m, err := c.ScenarioMatchup(sc, 0)
	if err != nil {
		return fail(err)
	}
	var counters map[string]struct {
		PlayerCounters []struct {
			Kind string `json:"kind"`
			N    int32  `json:"n"`
		} `json:"player_counters"`
	}
	if err := json.Unmarshal(pr.Setup, &counters); err != nil {
		return fail(err)
	}
	var stand []rules.OracleStandIn
	for s, key := range []string{"p0", "p1"} {
		for _, pc := range counters[key].PlayerCounters {
			stand = append(stand, rules.OracleStandIn{Seat: s, Counter: pc.Kind, N: pc.N})
		}
	}
	want := state.StepMain1
	if pr.Step != "" {
		s, ok := state.ParseStep(pr.Step)
		if !ok {
			return fail(fmt.Errorf("unknown step %q", pr.Step))
		}
		want = s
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
		return fail(err)
	}
	tbl, err := bridgeTable(set, c.Reg, m)
	if err != nil {
		return fail(err)
	}
	seed := sc.GameSeed(1)
	cfg := Config{ArrangeRestOrder: true, PriorityManaAsk: true}
	for _, name := range OfferSides {
		// gorge leads each kernel side to the asked step: the same passes go
		// to both, so the kernel's menu is read at gorge's position.
		g, err := NewGorgeSide(m, seed, cfg, nil)
		if err != nil {
			return fail(err)
		}
		var k Side
		if name != "gorge" {
			if k, err = SetSide(set, tbl, cfg)(m, seed); err != nil {
				return fail(err)
			}
			if name != "dirac" {
				if err = replayAs(k.(*realSide), seed, name == "dirac-playall"); err != nil {
					CloseSide(k)
					return fail(err)
				}
			}
		}
		if len(stand) > 0 {
			if err = standInCounters(g, k, stand); err != nil {
				return fail(err)
			}
		}
		menu, err := offerMenu(g, k, pr, want)
		if k != nil {
			CloseSide(k)
		}
		if err != nil {
			return fail(fmt.Errorf("%s: %w", name, err))
		}
		for _, w := range pr.Offers {
			ref, err := offerRef(m, sc, w.Card)
			if err != nil {
				return fail(err)
			}
			got := false
			for _, a := range menu {
				if a.Src() != ref {
					continue
				}
				line := w.Card + " " + a.String()
				if !slices.Contains(res.Menus[name], line) {
					res.Menus[name] = append(res.Menus[name], line)
				}
				if offerKind(a) == w.Kind && (w.Mode == nil || int(a.Mode()) == *w.Mode) {
					got = true
				}
			}
			if got != w.Want {
				res.Fails = append(res.Fails, fmt.Sprintf("%s: %s %s offered=%v, want %v", name, w.Kind, w.Card, got, w.Want))
			}
		}
	}
	return res
}

// standInCounters gives the players their setup counters (energy) on both
// sides, before the first decision is read.
func standInCounters(g *GorgeSide, k Side, stand []rules.OracleStandIn) error {
	for _, si := range stand {
		if err := g.E.ApplyOracleStandIn(si); err != nil {
			return err
		}
	}
	g.fr, g.dirty = nil, true
	if k == nil {
		return nil
	}
	done := false
	SetPreDecide(k, func(s *dirac.State) bool {
		if done {
			return false
		}
		done = true
		for _, si := range stand {
			s.StandInPlayerCounter(uint8(si.Seat), si.Counter, si.N)
		}
		return true
	})
	return nil
}

// replayAs restarts r as the bots' own configuration.
func replayAs(r *realSide, seed uint64, all bool) error {
	kc := dirac.PlayConfig()
	if all {
		kc = dirac.PlayAllConfig()
	}
	kc.NoElide, kc.ArrangeRestOrder, kc.PriorityManaAsk = r.kcfg.NoElide, r.kcfg.ArrangeRestOrder, r.kcfg.PriorityManaAsk
	st, err := kernelStart(r.m.Start)
	if err != nil {
		return err
	}
	var decks [dirac.MaxSeats][]kop.CardID
	for s := 0; s < r.m.NSeat(); s++ {
		for _, cd := range r.m.SeatDeck(s) {
			id := slices.Index(r.gname, cardName(cd))
			if id < 0 {
				return fmt.Errorf("%s is not in the table", cardName(cd))
			}
			decks[s] = append(decks[s], kop.CardID(id))
		}
	}
	r.kcfg = kc
	r.s.InitNStart(r.tbl, decks, r.n, seed, kc, st)
	return nil
}

// offerMenu passes both sides to the asked step with the asked seat holding
// priority on an empty stack, and returns k's menu there (gorge's when k is nil).
func offerMenu(g *GorgeSide, k Side, pr *OfferProbe, want state.Step) ([]Canon, error) {
	for i := 0; i < 400; i++ {
		d := g.Step()
		if d.Kind == DNone {
			return nil, fmt.Errorf("the game stopped: %v", g.Err())
		}
		kd := d
		if k != nil {
			if kd = k.Step(); kd.Kind != d.Kind || kd.Player != d.Player {
				return nil, fmt.Errorf("at decision %d gorge asks %v of p%d, the kernel %v of p%d", i, d.Kind, d.Player, kd.Kind, kd.Player)
			}
		}
		G := g.E.G
		if d.Kind == DPriority && d.Player == pr.Seat && G.Step == want && G.Active == state.PlayerID(pr.Active) && len(G.Stack) == 0 {
			return kd.Options, nil
		}
		pick := -1
		for j, a := range d.Options {
			if (a.Kind() == ActPass || a.Kind() == ActDone) && slices.Contains(kd.Options, a) {
				pick = j
				break
			}
		}
		if pick < 0 {
			return nil, fmt.Errorf("decision %d (%v of p%d) needs an answer", i, d.Kind, d.Player)
		}
		g.Apply(d.Options[pick])
		if k != nil {
			k.Apply(d.Options[pick])
		}
	}
	return nil, fmt.Errorf("the step was never reached")
}

// offerKind is the probe word for a menu action.
func offerKind(a Canon) string {
	switch k := a.Kind(); k {
	case ActPass, ActDone:
		return ""
	case ActPlayLand:
		return "play"
	default:
		if strings.HasPrefix(a.String(), "cast") {
			return "cast"
		}
		return "activate"
	}
}

// offerRef is the canonical ref of a "pN:Name" placement: a card's instance is
// its deck index, seat after seat (Matchup.InstanceCard).
func offerRef(m *Matchup, sc *Scenario, ref string) (Ref, error) {
	seat, name, ok := strings.Cut(ref, ":")
	if !ok || (seat != "p0" && seat != "p1") {
		return RefNone, fmt.Errorf("bad card ref %q", ref)
	}
	p := int(seat[1] - '0')
	base := 0
	for s := 0; s < p; s++ {
		base += len(m.SeatDeck(s))
	}
	name = canon.GorgeName(m.reg, name)
	for i, cd := range m.SeatDeck(p) {
		if cardName(cd) == name {
			return Ref(base + i), nil
		}
	}
	return RefNone, fmt.Errorf("no card %q", ref)
}
