package oracle

import (
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/state"
)

// acceptedGames are saved games whose only differences are payments both engines make legally (handproof.go), with their causes.
var acceptedGames = []struct {
	name, cause string
	n           int
}{
	{"accepted_archway_ends_the_game", CauseLoses, 1},
	{"accepted_collective_resistance_on_the_menu", CauseMenu, 3},
	{"accepted_obstinate_gargoyle_other_sources", CauseSources, 1},
}

// playProved replays testdata/dir/name.repro.json with AcceptPayments as given. before runs at each decision, before the answer.
func playProved(t *testing.T, dir, name string, accept bool, before func(c *PickCtx)) Result {
	t.Helper()
	return playPlanted(t, dir, name, accept, before, nil)
}

// playPlanted is playProved with a fault in what the kernel's side poses.
func playPlanted(t *testing.T, dir, name string, accept bool, before func(c *PickCtx), plant func(r *realSide, d *CDecision)) Result {
	t.Helper()
	return playWith(t, dir, name, accept, before, plant, nil)
}

// playWith is playPlanted, with the step check too when steps is set.
func playWith(t *testing.T, dir, name string, accept bool, before func(c *PickCtx), plant func(r *realSide, d *CDecision), steps *StepStats) Result {
	t.Helper()
	reg := synthReg(t)
	r, err := ReadRepro(filepath.Join("testdata", dir, name+".repro.json"))
	if err != nil {
		t.Fatal(err)
	}
	set := reproSet(t, r.Pool, r)
	m, err := r.Matchup(reg)
	if err != nil {
		t.Fatal(err)
	}
	tbl, _, _, err := set.Matchup(ReproEntries(reg, set, r.Cards[0]), ReproEntries(reg, set, r.Cards[1]))
	if err != nil {
		t.Fatal(err)
	}
	rc := r.RunConfig()
	rc.AcceptPayments = accept
	rc.MaxDecisions = len(r.Actions) + 30
	side, err := SetSide(set, tbl, rc.Config)(m, r.Seed)
	if err != nil {
		t.Fatal(err)
	}
	side.(*realSide).plant = plant
	script := &ScriptPolicy{Actions: r.Actions}
	pol := Policy(PolicyFunc(func(c *PickCtx) Canon {
		if before != nil {
			before(c)
		}
		return script.Pick(c)
	}))
	if steps != nil {
		rc, pol = StepCheck(rc, pol, r.Seed, steps)
	}
	return Lockstep(m, r.Seed, side, pol, rc)
}

// TestAcceptedPayments: the games fail as they are, and with AcceptPayments they play on, each difference listed.
func TestAcceptedPayments(t *testing.T) {
	t.Parallel()
	for _, g := range acceptedGames {
		t.Run(g.name, func(t *testing.T) {
			t.Parallel()
			off := playProved(t, "accepted", g.name, false, nil)
			if off.Div == nil || len(off.Accepted) != 0 {
				t.Fatalf("with the switch off: divergence %v, %d accepted; the game must fail", off.Div, len(off.Accepted))
			}
			on := playProved(t, "accepted", g.name, true, nil)
			if on.Div != nil {
				t.Fatalf("%v: %s", on.Div, on.Div.Detail)
			}
			if len(on.Accepted) != g.n || on.Decisions <= off.Decisions {
				t.Fatalf("%d accepted in %d decisions, want %d and more than %d", len(on.Accepted), on.Decisions, g.n, off.Decisions)
			}
			for _, a := range on.Accepted {
				if a.Cause != g.cause {
					t.Errorf("%s: cause %q, want %q", a.Play, a.Cause, g.cause)
				}
			}
			// The step check's copy follows a proof that gives several answers at once.
			var st StepStats
			if res := playWith(t, "accepted", g.name, true, nil, nil, &st); res.Div != nil || len(res.Accepted) != g.n || st.Beside == 0 {
				t.Errorf("with the step check: %v, %d accepted, %d questions compared", res.Div, len(res.Accepted), st.Beside)
			}
			var b strings.Builder
			PrintAccepted(&b, [][]AcceptedPayment{on.Accepted, nil})
			if !strings.Contains(b.String(), " in 1 games") || !strings.Contains(b.String(), on.Accepted[0].Play) {
				t.Errorf("printed: %s", b.String())
			}
		})
	}
}

// TestAcceptPaymentsWrongPosition: the same play with the same payment is no proof when anything else differs. gorge gets another
// position at the play: one more life, or a land the kernel pays with that gorge has tapped already. The game's payments have been
// alike since kickTapsPay, so a switch brings the difference back.
func TestAcceptPaymentsWrongPosition(t *testing.T) { // not parallel: the switch is the package's
	const name = "accepted_expel_the_unworthy_other_sources"
	if res := playProved(t, "accepted", name, false, nil); res.Div != nil {
		t.Errorf("the engines pay differently again: %v", res.Div)
	}
	dirac.DebugKickTapsLowered = true
	defer func() { dirac.DebugKickTapsLowered = false }()
	at := playProved(t, "accepted", name, true, nil).Accepted[0].Decision
	for what, change := range map[string]func(g *state.Game, p state.PlayerID){
		"life":       func(g *state.Game, p state.PlayerID) { g.Players[p].Life++ },
		"their life": func(g *state.Game, p state.PlayerID) { g.Players[1-p].Life-- },
		"tapped land": func(g *state.Game, p state.PlayerID) {
			for id := range state.ObjID(1000) {
				if o := g.Obj(id); o != nil && o.Zone == state.ZBattlefield && o.Controller == p && !o.Tapped && o.Face().Name == "Plains" {
					o.Tapped = true
					return
				}
			}
			t.Error("no Plains to tap")
		},
	} {
		res := playProved(t, "accepted", name, true, func(c *PickCtx) {
			if c.Seq == at {
				change(c.G.E.G, state.PlayerID(c.D.Player))
			}
		})
		if res.Div == nil || len(res.Accepted) != 0 {
			t.Errorf("%s: the game passes, %d accepted", what, len(res.Accepted))
		} else if !strings.Contains(res.Div.Detail, "not proved by hand") {
			t.Errorf("%s: failed for another reason: %v: %s", what, res.Div, res.Div.Detail)
		}
	}
}

// TestAcceptPaymentsOldFaults: faults fixed since, put back, still fail with AcceptPayments on: a play the kernel lacks, one it
// offers and takes back, one gorge can't make however it taps.
func TestAcceptPaymentsOldFaults(t *testing.T) {
	for _, tc := range []struct {
		what, dir, game string
		fault           *bool
	}{
		{"a missing play", "rehearsal", "rehearsal_herigast_emerged_from_a_freed_nantuko", &dirac.DebugNoEmergeFreed},
		{"a play taken back", "repro", "library_cast_payment_moves_the_library_top", &dirac.DebugLibFloatStrandsOff},
	} {
		if res := playProved(t, tc.dir, tc.game, true, nil); res.Div != nil || len(res.Accepted) != 0 {
			t.Errorf("%s: without the fault: %v, %d accepted", tc.what, res.Div, len(res.Accepted))
		}
		*tc.fault = true
		res := playProved(t, tc.dir, tc.game, true, nil)
		*tc.fault = false
		if res.Div == nil {
			t.Errorf("%s passes: %d accepted", tc.what, len(res.Accepted))
		} else {
			t.Logf("%s: %v: %s", tc.what, res.Div, res.Div.Detail)
		}
	}
}

// The planted faults: dropChoice has the kernel lose the first choice of a list while it makes a play, dropLast the last one, and
// askMore has it ask for an optional target after each cast.
func dropChoice(r *realSide, d *CDecision) {
	if d.Kind == DChoose && r.s.MakingPlay() && len(d.Options) > 1 && d.Options[0].Kind() != ActDone {
		d.Options = d.Options[1:]
	}
}

func dropLast(r *realSide, d *CDecision) {
	if n := len(d.Options); d.Kind == DChoose && r.s.MakingPlay() && n > 1 && d.Options[n-1].Kind() != ActDone {
		d.Options = d.Options[:n-1]
	}
}

func askMore(r *realSide, d *CDecision) {
	if r.cast && d.Kind != DNone {
		*d = CDecision{Kind: DTarget, Player: r.d.Player, Options: []Canon{Pack(ActDone, RefNone, RefNone, 0)}}
		r.extra = true
	}
}

// pickItself has the kernel choose what a play sacrifices without asking.
func pickItself(r *realSide, d *CDecision) {
	if o := d.Options; d.Kind == DChoose && r.s.MakingPlay() && len(o) > 1 && o[0].Kind() == sacrificeKind() {
		r.Apply(o[0])
		*d = r.Step()
	}
}

// askSacrifice has the kernel ask for a sacrifice after each cast and drop the answer.
func askSacrifice(r *realSide, d *CDecision) {
	if !r.cast || d.Kind == DNone {
		return
	}
	var p Projection
	r.Project(&p)
	var os []Canon
	for i := range int(p.NInst) {
		if c := &p.Cards[i]; c.Zone == uint8(state.ZBattlefield) && c.Controller == r.d.Player && c.Toughness > 0 {
			os = append(os, Pack(sacrificeKind(), Ref(i), RefNone, 0))
		}
	}
	r.cast = false // only right after the cast
	if len(os) > 0 {
		*d, r.extra = CDecision{Kind: DChoose, Player: r.d.Player, Options: os}, true
	}
}

func sacrificeKind() CanonKind {
	c, _ := chooseCode("sacrifice")
	return ActChoose + CanonKind(c)
}

// TestAcceptPaymentsPlantedFaults: a choice the kernel's list lacks, a question it asks too many and one it doesn't ask fail, though
// the payment and the position are the same (all were accepted once).
func TestAcceptPaymentsPlantedFaults(t *testing.T) {
	t.Parallel()
	for _, tc := range []struct {
		game  string
		plant func(r *realSide, d *CDecision)
	}{
		{"planted_choice_missing", dropChoice},
		{"planted_choice_missing", dropLast},
		{"planted_question_too_many", askMore},
		{"planted_sacrifice_not_asked", pickItself},
		{"planted_sacrifice_too_many", askSacrifice},
	} {
		if res := playProved(t, "accepted", tc.game, true, nil); res.Div != nil || len(res.Accepted) != 0 {
			t.Errorf("%s without its fault: %v, %d accepted", tc.game, res.Div, len(res.Accepted))
		}
		if res := playPlanted(t, "accepted", tc.game, true, nil, tc.plant); res.Div == nil || len(res.Accepted) != 0 {
			t.Errorf("%s: %v, %d accepted; the game must fail", tc.game, res.Div, len(res.Accepted))
		} else if own := "the kernel does not ask gorge's"; tc.game == "planted_sacrifice_not_asked" && !strings.Contains(res.Div.Detail, own) {
			t.Errorf("%s: gorge's own payment doesn't show it: %s", tc.game, res.Div.Detail)
		}
	}
}

// dropSacrifice is dropChoice for sacrifices alone.
func dropSacrifice(r *realSide, d *CDecision) {
	if len(d.Options) > 0 && d.Options[0].Kind() == sacrificeKind() {
		dropChoice(r, d)
	}
}

// TestAcceptPaymentsTowerSacrifice: a play that gorge's menu is said to lack is paid with Phyrexian Tower, which gorge, tapping it
// by hand, asks for its sacrifice before the play. The kernel must have asked too, with the same choices.
func TestAcceptPaymentsTowerSacrifice(t *testing.T) {
	t.Parallel()
	for _, tc := range []struct {
		what  string
		at    int
		play  string
		plant func(r *realSide, d *CDecision)
		ok    bool
	}{
		{"no fault", 728, "Expanding Ooze", nil, true},
		{"no fault", 743, "Ripples of Undeath", nil, true},
		{"not asked", 728, "Expanding Ooze", pickItself, false},
		{"not asked", 743, "Ripples of Undeath", pickItself, false},
		{"a choice missing", 728, "Expanding Ooze", dropSacrifice, false},
	} {
		var k *realSide // the game's own, the first to pose a question
		tried, faulty := false, false
		playPlanted(t, "accepted", "planted_sacrifice_to_a_tower", true, func(c *PickCtx) {
			if c.Seq != tc.at {
				return
			}
			ko := c.D.Options
			i := slices.IndexFunc(ko, func(a Canon) bool { return isPlay(a) && strings.HasPrefix(c.G.playName(a), tc.play) })
			if i < 0 {
				return
			}
			tried, faulty = true, true
			p := newPaymentProver(&RunConfig{AcceptPayments: true}, c.G, k)
			ok := p.menu(&Result{Decisions: c.Seq}, slices.Delete(slices.Clone(ko), i, i+1), ko)
			faulty = false
			if ok != tc.ok {
				t.Errorf("%s, %s: proved %v, %s", tc.play, tc.what, ok, p.why)
			}
		}, func(r *realSide, d *CDecision) {
			if k == nil {
				k = r
			}
			if faulty && tc.plant != nil {
				tc.plant(r, d)
			}
		})
		if !tried {
			t.Errorf("%s, %s: the play is not there", tc.play, tc.what)
		}
	}
}

// TestChoicesLeft: with two creatures, a play's own sacrifice leaves Phyrexian Tower one choice only when it comes first.
func TestChoicesLeft(t *testing.T) {
	c := &GorgeSide{}
	c.id.obj = []state.ObjID{0, 11, 12}
	a, b := Pack(sacrificeKind(), 1, RefNone, 0), Pack(sacrificeKind(), 2, RefNone, 0)
	tower := handSacrifice{id: 11, from: []state.ObjID{11, 12}}
	for _, tc := range []struct {
		what string
		ln   kernelLine
		want int
	}{
		{"the play took the other first", kernelLine{answers: []Canon{b}, opts: [][]Canon{{a, b}}}, 1},
		{"the source took its own first, unasked", kernelLine{answers: []Canon{b}, opts: [][]Canon{{b}}}, 2},
		{"nothing was asked", kernelLine{}, 2},
	} {
		if n := c.choicesLeft(tower, &tc.ln); n != tc.want {
			t.Errorf("%s: %d choices, want %d", tc.what, n, tc.want)
		}
	}
}

// TestWaste: what a payment spends beyond another one.
func TestWaste(t *testing.T) {
	bf, gy := uint8(state.ZBattlefield), uint8(state.ZGraveyard)
	at := func(life int32, energy int16, cards ...CardProj) *Projection {
		p := &Projection{NInst: 3}
		p.Life[0], p.Energy[0] = life, energy
		copy(p.Cards[:], cards)
		return p
	}
	up, tapped, gone := CardProj{Zone: bf}, CardProj{Zone: bf, Flags: FTapped}, CardProj{Zone: gy}
	start := at(20, 3, up, up, up)
	for _, tc := range []struct {
		ref, ker *Projection
		want     string
	}{
		{at(20, 3, tapped, up, up), at(20, 3, up, tapped, up), ""},
		{at(20, 3, tapped, up, up), at(20, 3, tapped, tapped, up), "1 permanents tapped"},
		{at(20, 3, tapped, tapped, up), at(20, 3, gone, up, up), "1 permanents gone"},
		{at(20, 3, tapped, up, up), at(18, 2, tapped, up, up), "2 life, 1 energy"},
		{at(18, 3, up, up, up), at(20, 2, up, up, up), ""},
		{at(20, 3, gone, up, up), at(20, 3, tapped, tapped, up), ""},
	} {
		if got := waste(start, tc.ref, tc.ker, 0); got != tc.want {
			t.Errorf("waste %q, want %q", got, tc.want)
		}
	}
}
