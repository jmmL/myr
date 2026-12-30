package oracle

import (
	"fmt"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/engine/state"
)

// fuzzFaultBoard is one scripted start whose first main phase offers, or does
// not offer, one cast (mode: 0 plain, 1 kicked, 2 flashback).
type fuzzFaultBoard struct {
	name, focus string
	p0          string // seat 0's setup
	card        string
	zone        state.Zone
	mode        int
	want        bool
	paid        bool // the cast goes through: it leaves the hand
}

// autopayLeavesOut: casts gorge's autopay surface does not list, having no
// payment plan for them.
var autopayLeavesOut = map[string]bool{"eaten_alive_pays": true}

var fuzzFaultBoards = []fuzzFaultBoard{
	// Herigast grants emerge to a creature spell that also sacrifices a creature
	{"herigast_two", "Arbiter of Woe",
		`"battlefield":["Herigast, Erupting Nullkite","Grizzly Bears","Swamp","Swamp"],"hand":["Arbiter of Woe"]`, "Arbiter of Woe", state.ZHand, 0, true, false},
	{"herigast_alone", "Arbiter of Woe",
		`"battlefield":["Herigast, Erupting Nullkite","Swamp","Swamp"],"hand":["Arbiter of Woe"]`, "Arbiter of Woe", state.ZHand, 0, false, false},
	// the creatures tapped for a cost cannot be the ones that make its mana
	{"eladamri_elves", "Eladamri, Korvecdal",
		`"battlefield":["Eladamri, Korvecdal","Infestation Sage","Llanowar Elves","Llanowar Elves"],"hand":["Grizzly Bears"]`, "Eladamri, Korvecdal", state.ZBattlefield, 0, true, false},
	// the one source of {G} stays untapped, whichever creature is chosen first
	{"eladamri_voidcraw", "Eladamri, Korvecdal",
		`"battlefield":["Eladamri, Korvecdal","Fanatic of Rhonas","Snapping Voidcraw","Grizzly Bears"],"hand":["Plains"]`, "Eladamri, Korvecdal", state.ZBattlefield, 0, true, false},
	// the {3}{B} part takes a second {B} from a dual land whose other colour
	// comes first
	{"eaten_alive_pays", "Eaten Alive",
		`"battlefield":["Grizzly Bears","Dismal Backwater","Dismal Backwater","Wastes","Wastes","Wastes"],"hand":["Eaten Alive"]`, "Eaten Alive", state.ZHand, 0, true, true},
}

// TestFuzzFaultBoardsLockstep: both engines list each board's cast, or neither
// does, and a listed cast is played out in lockstep.
func TestFuzzFaultBoardsLockstep(t *testing.T) {
	t.Parallel()
	c, err := OpenCorpus(corpusDirOrSkip(t), "")
	if err != nil {
		t.Fatal(err)
	}
	for _, b := range fuzzFaultBoards {
		for _, autopay := range []bool{true, false} {
			if autopay && autopayLeavesOut[b.name] {
				continue
			}
			t.Run(fmt.Sprintf("%s_autopay%v", b.name, autopay), func(t *testing.T) {
				t.Parallel()
				fuzzFaultBoardLockstep(t, c, b, autopay)
			})
		}
	}
}

// fuzzFaultBoardLockstep returns gorge's side as the game was left.
func fuzzFaultBoardLockstep(t *testing.T, c *Corpus, b fuzzFaultBoard, autopay bool) *GorgeSide {
	t.Helper()
	res, lead, main1, offered := playFuzzFaultBoard(t, c, b, autopay)
	t.Logf("main phase 1: %v, tapped %d, battlefield after %d, stack %d", actionStrings(main1), tappedOf(lead), len(lead.E.G.Zone(state.ZBattlefield, 0)), len(lead.E.G.Stack))
	if res.Div != nil {
		t.Fatalf("diverged at decision %d: %s %s %v (%s) gorge %v kernel %v", res.Div.At, res.Div.What, res.Div.Field,
			res.Div.Diff, res.Div.Detail, res.Div.RefOptions, res.Div.KerOptions)
	}
	if main1 == nil {
		t.Fatalf("precondition: seat 0 never held priority in main phase 1 (%d decisions, stall %q)", res.Decisions, res.Stall)
	}
	if offered != b.want {
		t.Errorf("the cast is listed: %v, want %v", offered, b.want)
	}
	if b.paid && slices.ContainsFunc(lead.E.G.Zone(state.ZHand, 0), func(id state.ObjID) bool { return firstFaceName(lead.E.G, id) == b.card }) {
		t.Errorf("%s was taken back to hand", b.card)
	}
	return lead
}

// playFuzzFaultBoard plays the board's cast on both engines: the result, gorge's side as it was left, the plays of the first main
// phase, and whether the cast was among them.
func playFuzzFaultBoard(t *testing.T, c *Corpus, b fuzzFaultBoard, autopay bool) (Result, *GorgeSide, []Canon, bool) {
	t.Helper()
	sc, err := ParseScenario([]byte(fmt.Sprintf(`{"format":"gorge-start-1","focus":%q,"players":2,"opponent":"passive","active":0,
 "setup":{"p0":{%s},"p1":{}}}`, b.focus, b.p0)))
	if err != nil {
		t.Fatal(err)
	}
	m, err := c.ScenarioMatchup(sc, 0)
	if err != nil {
		t.Fatal(err)
	}
	var names [2][]string
	var decks [2][]cardset.Entry
	for seat := range decks {
		for _, cd := range m.SeatDeck(seat) {
			names[seat] = append(names[seat], cardName(cd))
			decks[seat] = append(decks[seat], cardset.Entry{Name: cardName(cd), Count: 1})
		}
	}
	set := cardset.Raw(printedDelveSet(t, names))
	tbl, _, _, err := set.Matchup(decks[0], decks[1])
	if err != nil {
		t.Fatal(err)
	}
	cfg := Config{GorgeAutopaySurface: autopay}
	seed := sc.GameSeed(1)
	lead, err := NewGorgeSide(m, seed, cfg, nil)
	if err != nil {
		t.Fatal(err)
	}
	scriptedStartPlaced(t, lead, m, seed)
	src := RefNone
	for _, id := range lead.E.G.Zone(b.zone, 0) {
		if firstFaceName(lead.E.G, id) == b.card {
			src = lead.InstRef(id)
		}
	}
	if src == RefNone {
		t.Fatalf("precondition: no %s in its zone", b.card)
	}
	k, err := SetSide(set, tbl, cfg)(m, seed)
	if err != nil {
		t.Fatal(err)
	}
	defer CloseSide(k)
	var main1 []Canon
	offered := false
	policy := PolicyFunc(func(p *PickCtx) Canon {
		if main1 == nil && p.D.Kind == DPriority && p.D.Player == 0 && p.G.E.G.Step == state.StepMain1 {
			main1 = slices.Clone(p.D.Options)
			for _, a := range main1 {
				if a.Kind() != ActPass && a.Src() == src {
					offered = true
					return a
				}
			}
		}
		if p.D.Player == 0 && p.D.Kind != DPriority {
			return p.D.Options[len(p.D.Options)-1]
		}
		return p.D.Options[0]
	})
	res := LockstepLed(m, seed, lead, k, policy, RunConfig{Config: cfg, MaxDecisions: 14, MaxTurns: 2})
	return res, lead, main1, offered
}

func tappedOf(g *GorgeSide) (n int) {
	for _, id := range g.E.G.Zone(state.ZBattlefield, 0) {
		if g.E.G.Obj(id).Tapped {
			n++
		}
	}
	return n
}
