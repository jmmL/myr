package oracle

import (
	"encoding/json"
	"fmt"
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/rules"
	"github.com/adams-shaun/gorge/engine/state"
)

// Pay probes: every play a position offers a trained bot, and every way the bot
// can make it, with what each way paid. Nothing here says what is right: the
// probe reports the position and the changes, and dirac/support/paycheck works
// out the legal ones from the cards' printed text, without either engine.

// PayProbe is one position.
type PayProbe struct {
	Name   string          `json:"name"`
	Card   string          `json:"card"` // a card of the setup, which the position is about
	Setup  json.RawMessage `json:"setup"`
	Seat   uint8           `json:"seat"`
	Active uint8           `json:"active,omitempty"`
	Step   string          `json:"step,omitempty"` // default main1
	// Prelude makes plays of the seat first ("cast:p0:Name", "activate:p0:Name"),
	// each with the first answer to every question, and resolves them: a setup
	// can't hold tokens.
	Prelude []string `json:"prelude,omitempty"`
}

// PayCard is one card or token of the position.
type PayCard struct {
	Ref      int    `json:"ref"`
	Name     string `json:"name"`
	Zone     string `json:"zone"`
	Owner    uint8  `json:"owner"`
	Ctrl     uint8  `json:"ctrl"`
	Tapped   bool   `json:"tapped,omitempty"`
	Sick     bool   `json:"sick,omitempty"`
	Token    bool   `json:"token,omitempty"`
	FaceDown bool   `json:"facedown,omitempty"`
	Power    int16  `json:"power,omitempty"`
	Tough    int16  `json:"toughness,omitempty"`
}

// PayPosition is the position the menu was read in.
type PayPosition struct {
	Cards  []PayCard   `json:"cards"` // every card not in a library
	Life   [2]int32    `json:"life"`
	Energy [2]int      `json:"energy"`
	Pool   [2][6]int16 `json:"pool"` // WUBRGC
}

// PayLine is one way to make a play, up to the next priority.
type PayLine struct {
	Answers []string       `json:"answers"`
	Tapped  []int          `json:"tapped,omitempty"`
	Moved   map[int]string `json:"moved,omitempty"` // ref -> zone it is in now ("" for a token that ceased to exist)
	Targets []string       `json:"targets,omitempty"`
	Life    [2]int32       `json:"life"`   // change
	Energy  [2]int         `json:"energy"` // change
	Pool    [6]int16       `json:"pool"`   // the payer's, after
	Stack   int            `json:"stack"`
	// Failed: the play was reversed, or the engine stopped.
	Failed string `json:"failed,omitempty"`
}

// PayPlay is one line of the menu.
type PayPlay struct {
	Kind  string    `json:"kind"` // cast, activate, play or special
	Ref   int       `json:"ref"`
	Name  string    `json:"name"`
	Mode  int       `json:"mode"`
	Code  string    `json:"code"`
	Lines []PayLine `json:"lines"`
	Cut   bool      `json:"cut,omitempty"` // more ways than the probe lists
}

// PayResult is one probe's report.
type PayResult struct {
	Name     string      `json:"name"`
	Err      string      `json:"error,omitempty"`
	Position PayPosition `json:"position"`
	Plays    []PayPlay   `json:"plays"`
}

// payMaxLines bounds the ways listed of one play.
const payMaxLines = 3000

// ProbePayments runs one probe on dirac in the trained bots' settings.
func (c *Corpus) ProbePayments(pr *PayProbe, table BridgeTable) (res PayResult) {
	res.Name = pr.Name
	fail := func(err error) PayResult { res.Err = err.Error(); return res }
	r, err := c.payPosition(pr, table)
	if err != nil {
		return fail(err)
	}
	defer CloseSide(r)
	r = r.fork(true)
	for _, w := range pr.Prelude {
		if err := r.prelude(w, pr.Seat); err != nil {
			return fail(err)
		}
	}
	d := r.Step()
	if d.Kind != DPriority || d.Player != pr.Seat {
		return fail(fmt.Errorf("the position asks %v of p%d", d.Kind, d.Player))
	}
	var start Projection
	r.Project(&start)
	res.Position = r.payState(&start)
	for _, a := range d.Options {
		if a.Kind() == ActPass {
			continue
		}
		kind := offerKind(a)
		switch a.Kind() {
		case ActSpecial:
			kind = "special"
		case ActCastAirbend, ActCastKickedAlt: // String has no name for them
			kind = "cast"
		}
		p := PayPlay{Kind: kind, Ref: int(a.Src()), Name: r.cardLabel(a.Src()), Mode: int(a.Mode()), Code: a.String()}
		if a.Kind() == ActPlayLand {
			res.Plays = append(res.Plays, p)
			continue
		}
		f := r.fork(true)
		f.Step()
		src := f.actionSource(a)
		f.s.ClearHeld()
		f.Apply(a)
		f.payLines(&start, src, pr.Seat, nil, nil, &p)
		res.Plays = append(res.Plays, p)
	}
	return res
}

// payPosition is a kernel side at the asked priority (ProbeOffers' set-up).
func (c *Corpus) payPosition(pr *PayProbe, table BridgeTable) (*realSide, error) {
	raw, _ := json.Marshal(map[string]any{"setup": pr.Setup})
	sc, err := BridgeScenario(&BridgeCase{Card: pr.Card, Name: pr.Name, Raw: raw})
	if err != nil {
		return nil, err
	}
	sc.Active = int(pr.Active)
	m, err := c.ScenarioMatchup(sc, 0)
	if err != nil {
		return nil, err
	}
	var counters map[string]struct {
		PlayerCounters []struct {
			Kind string `json:"kind"`
			N    int32  `json:"n"`
		} `json:"player_counters"`
	}
	if err := json.Unmarshal(pr.Setup, &counters); err != nil {
		return nil, err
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
			return nil, fmt.Errorf("unknown step %q", pr.Step)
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
		return nil, err
	}
	tbl, err := bridgeTable(set, c.Reg, m)
	if err != nil {
		return nil, err
	}
	seed := sc.GameSeed(1)
	var cfg Config // neither of the adapter's extra asks: the bots play without them
	g, err := NewGorgeSide(m, seed, cfg, nil)
	if err != nil {
		return nil, err
	}
	k, err := SetSide(set, tbl, cfg)(m, seed)
	if err != nil {
		return nil, err
	}
	if len(stand) > 0 {
		if err := standInCounters(g, k, stand); err != nil {
			return nil, err
		}
	}
	_, err = offerMenu(g, k, &OfferProbe{Seat: pr.Seat, Active: pr.Active}, want)
	return k.(*realSide), err
}

// payLines answers every question in every way.
func (r *realSide) payLines(start *Projection, src dirac.Obj, p uint8, answers, targets []string, out *PayPlay) {
	if len(out.Lines) >= payMaxLines {
		out.Cut = true
		return
	}
	defer func() {
		if x := recover(); x != nil {
			out.Lines = append(out.Lines, PayLine{Answers: answers, Targets: targets, Failed: fmt.Sprintf("crash: %v", x)})
		}
	}()
	d := r.Step()
	if d.Kind == DPriority || d.Kind == DNone || len(answers) > 40 {
		ln := PayLine{Answers: answers, Targets: targets}
		switch over, _ := r.s.Terminal(); {
		case r.s.StallReason() != 0:
			ln.Failed = "stopped: " + r.CapacityStall()
		case d.Kind == DNone && !over, len(answers) > 40:
			ln.Failed = "no end"
		case r.s.Held(src):
			ln.Failed = "reversed"
		}
		r.payChange(start, p, &ln)
		out.Lines = append(out.Lines, ln)
		return
	}
	if why := r.askAgain(); why != "" {
		out.Lines = append(out.Lines, PayLine{Answers: answers, Targets: targets, Failed: "asked again: " + why})
	}
	for _, a := range d.Options {
		f := r.fork(true)
		f.d, f.opts = r.d, slices.Clone(r.opts) // answered as posed
		f.Apply(a)
		t := targets
		if a.Kind() == ActTarget {
			t = append(slices.Clone(targets), r.targetLabel(a.Tgt()))
		}
		s := strings.TrimSuffix(a.String(), "(-,-,0)")
		if int(a.Src()) < MaxInst {
			s += "=" + r.cardLabel(a.Src())
		}
		f.payLines(start, src, p, append(slices.Clone(answers), s), t, out)
	}
}

func (r *realSide) targetLabel(t Ref) string {
	if int(t) < MaxInst {
		return fmt.Sprintf("%d", int(t))
	}
	if t == RefPlayer || t == RefPlayer+1 {
		return fmt.Sprintf("p%d", t-RefPlayer)
	}
	return Pack(ActTarget, RefNone, t, 0).String()
}

// cardLabel is the name of the card or token at instance t.
func (r *realSide) cardLabel(t Ref) string {
	r.s.Project(&r.kp)
	if int(t) >= int(r.kp.NObj) || int(t) >= MaxInst {
		return ""
	}
	return r.gname[r.kp.Objs[t].Card]
}

func zoneLabel(z uint8) string {
	if z == ZoneCeased {
		return ""
	}
	return state.Zone(z).String()
}

func (r *realSide) payState(p *Projection) (out PayPosition) {
	for i := 0; i < int(p.NInst); i++ {
		c := &p.Cards[i]
		if z := state.Zone(c.Zone); c.Zone == ZoneCeased || z == state.ZLibrary || z == state.ZSideboard {
			continue
		}
		out.Cards = append(out.Cards, PayCard{Ref: i, Name: r.cardLabel(Ref(i)), Zone: zoneLabel(c.Zone), Owner: c.Owner, Ctrl: c.Controller,
			Tapped: c.Flags&FTapped != 0, Sick: c.Flags&FSummonSick != 0, Token: c.Flags&FToken != 0, FaceDown: c.Flags&FFaceDown != 0, Power: c.Power, Tough: c.Toughness})
	}
	out.Pool = p.Pool
	for s := range 2 {
		out.Life[s], out.Energy[s] = p.Life[s], int(p.Energy[s])
	}
	return out
}

func (r *realSide) payChange(start *Projection, p uint8, ln *PayLine) {
	var end Projection
	r.Project(&end)
	for i := 0; i < int(start.NInst); i++ {
		x, y := &start.Cards[i], &end.Cards[i]
		if x.Zone != y.Zone {
			if ln.Moved == nil {
				ln.Moved = map[int]string{}
			}
			ln.Moved[i] = zoneLabel(y.Zone)
		} else if y.Flags&^x.Flags&FTapped != 0 {
			ln.Tapped = append(ln.Tapped, i)
		}
	}
	for s := range 2 {
		ln.Life[s] = int32(end.Life[s]) - int32(start.Life[s])
		ln.Energy[s] = int(end.Energy[s]) - int(start.Energy[s])
	}
	ln.Pool = end.Pool[p]
	ln.Stack = int(end.NStack)
}

// prelude makes one play and resolves the stack, answering each question with its first option.
func (r *realSide) prelude(what string, p uint8) error {
	kind, name, _ := strings.Cut(what, ":")
	_, name, _ = strings.Cut(name, ":")
	d := r.Step()
	at := slices.IndexFunc(d.Options, func(a Canon) bool { return offerKind(a) == kind && r.cardLabel(a.Src()) == name })
	if at < 0 {
		return fmt.Errorf("prelude %s is not offered: %v", what, actionStrings(d.Options))
	}
	r.Apply(d.Options[at])
	for range 200 {
		d = r.Step()
		if d.Kind == DNone {
			return fmt.Errorf("prelude %s ended the game", what)
		}
		if d.Kind == DPriority {
			var pr Projection
			r.Project(&pr)
			if pr.NStack == 0 && d.Player == p {
				return nil
			}
			r.Apply(Pack(ActPass, RefNone, RefNone, 0))
			continue
		}
		r.Apply(d.Options[0])
	}
	return fmt.Errorf("prelude %s has no end", what)
}
