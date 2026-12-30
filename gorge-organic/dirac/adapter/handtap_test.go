package adapter

import (
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// handGame is a game of the play surface between two deck files, seat 0 tapping by hand (hand = 1).
func handGame(t testing.TB, set string, files [2]string, seed uint64, hand uint8) *Game {
	t.Helper()
	reg := testutil.CorpusRegistry(t)
	e, err := New([]string{set}, reg, dirac.SurfacePlay)
	if err != nil {
		t.Skip(err)
	}
	for i := range e.sets {
		e.sets[i] = cardset.AllowUnverified(e.sets[i])
	}
	var decks [][]*cards.Card
	for _, f := range files {
		_, d, err := deck.Load(reg, f)
		if err != nil {
			t.Fatal(err)
		}
		decks = append(decks, d)
	}
	gm, err := e.New(game.Config{Seed: seed, Names: []string{"p0", "p1"}, Decks: decks, Mulligans: 1, KeepBest: 1, HandTap: hand})
	if err != nil {
		t.Fatal(err)
	}
	return gm.(*Game)
}

func benchFiles(t testing.TB) []string {
	fs, err := filepath.Glob(filepath.Join("..", "testdata", "bench", "fdn", "*.json"))
	if err != nil || len(fs) < 2 {
		t.Fatal("no bench decks")
	}
	return fs
}

func submit(t testing.TB, g *Game, in decision.Intent) {
	t.Helper()
	d := g.Pending()
	in.Seq, in.Player = d.Seq, d.Player
	if err := g.Submit(in); err != nil {
		t.Fatalf("%v: %+v", err, d)
	}
}

func pick(t testing.TB, g *Game, i int) { t.Helper(); submit(t, g, decision.Intent{Choices: []int{i}}) }

func ofKind(d *decision.Decision, kind string) []decision.Option {
	var out []decision.Option
	for _, o := range d.Options {
		if o.Kind == kind {
			out = append(out, o)
		}
	}
	return out
}

// toChoice plays until seat 0, at priority with an empty pool in a game where hand taps are on, can pay for a cast in more than one
// way, and returns that cast.
func toChoice(t testing.TB, g *Game) *decision.PaymentAction {
	t.Helper()
	for i := 0; i < 600 && g.Pending() != nil; i++ {
		g.EnsureTaps()
		if d := g.Pending(); d.Player == 0 && d.Kind == decision.KPriority {
			for j := range d.PaymentActions {
				if a := &d.PaymentActions[j]; len(ofKind(d, "activate")) > len(a.Taps)+1 && len(a.Taps) > 1 {
					return a
				}
			}
			if lands := ofKind(d, "play_land"); len(lands) == 0 { // save mana: play lands and pass
				pick(t, g, ofKind(d, "pass")[0].Index)
				continue
			}
		}
		repairFirst(t, g)
	}
	t.Fatal("no cast with a choice of lands came up")
	return nil
}

func untapped(g *Game, id state.ObjID) bool { return !g.Board().Obj(id).Tapped }

// position is g's kernel position. The number of its loaded tables is cleared: two games of the same decks may hold different ones.
func position(g *Game) *dirac.State {
	s := new(dirac.State)
	g.CopyState(s)
	*(*uint16)(reflect.ValueOf(s).Elem().FieldByName("tbl").Addr().UnsafePointer()) = 0
	return s
}

func TestHandTapAtPriority(t *testing.T) {
	fs := benchFiles(t)
	g := handGame(t, "fdn", [2]string{fs[0], fs[1]}, 7, 1)
	toChoice(t, g)
	tap := ofKind(g.Pending(), "activate")[0]
	if !strings.HasPrefix(tap.Label, "Tap ") || !strings.HasSuffix(tap.Label, " for mana") {
		t.Errorf("label %q", tap.Label)
	}
	pick(t, g, tap.Index)
	d := g.Pending()
	pool := g.Board().Players[0].Pool
	n := 0
	for _, x := range pool {
		n += int(x)
	}
	if d.Kind != decision.KPriority || d.Player != 0 || untapped(g, tap.Obj) || n != 1 {
		t.Fatalf("after the tap: %s of player %d, untapped %v, pool %v", d.Kind, d.Player, untapped(g, tap.Obj), pool)
	}
	if slices.ContainsFunc(ofKind(d, "activate"), func(o decision.Option) bool { return o.Obj == tap.Obj }) {
		t.Error("a tapped land is still offered")
	}
}

func TestHandPayWindow(t *testing.T) {
	fs := benchFiles(t)
	g := handGame(t, "fdn", [2]string{fs[0], fs[1]}, 7, 1)
	a := toChoice(t, g)
	card := a.Cast.Object
	start := position(g)
	announce := func() {
		t.Helper()
		for _, x := range g.Pending().PaymentActions {
			if x.Cast.Object == card {
				submit(t, g, decision.Intent{Announce: &decision.AnnounceSelection{ActionID: x.ID}})
				return
			}
		}
		t.Fatal("the cast is no longer offered")
	}
	kind := func(k string) int {
		t.Helper()
		o := ofKind(g.Pending(), k)
		if len(o) == 0 {
			t.Fatalf("no %s in %+v", k, g.Pending())
		}
		return o[0].Index
	}
	announce()
	w := g.Pending().ManaPayment
	if w == nil || w.Card != card || total(w.Owed) != total(w.Cost) || len(w.AutoFill) == 0 {
		t.Fatalf("window %+v", w)
	}
	// a source that the plan would not tap
	var own decision.Option
	for _, o := range ofKind(g.Pending(), "mana") {
		if !slices.Contains(w.AutoFill, o.Obj) {
			own = o
		}
	}
	if own.Obj == 0 {
		t.Skip("every payment is the plan's")
	}
	pick(t, g, own.Index)
	if o := g.Pending().ManaPayment.Owed; total(o) >= total(w.Owed) || untapped(g, own.Obj) {
		t.Errorf("a tap left %+v owing of %+v", o, w.Owed)
	}
	pick(t, g, kind(decision.OptUndoTap))
	if !reflect.DeepEqual(position(g), start) {
		t.Error("undoing the only tap did not restore the position")
	}
	pick(t, g, ofKind(g.Pending(), "mana")[0].Index)
	pick(t, g, kind(decision.OptCancelCast))
	if d := g.Pending(); d.Kind != decision.KPriority || !reflect.DeepEqual(position(g), start) {
		t.Errorf("cancelling did not restore the position (%s)", d.Kind)
	}
	announce()
	pick(t, g, func() int { // the same source again
		for _, o := range ofKind(g.Pending(), "mana") {
			if o.Obj == own.Obj {
				return o.Index
			}
		}
		t.Fatal("the source is gone")
		return 0
	}())
	for g.Pending().ManaPayment != nil {
		pick(t, g, kind(decision.OptAutoFill))
	}
	if untapped(g, own.Obj) || g.Board().Obj(card).Zone == state.ZHand && g.Pending().Kind == decision.KPriority {
		t.Error("the cast did not use the chosen source, or did not begin")
	}
}

// TestHandTapsUnused plays the same answers with and without the taps on: the options that both games offer are the same and in the
// same places, seat 1 is offered no tap, and the positions stay equal.
func TestHandTapsUnused(t *testing.T) {
	fs := benchFiles(t)
	for seed := uint64(1); seed <= 6; seed++ {
		files := [2]string{fs[int(seed)%len(fs)], fs[int(seed*3+1)%len(fs)]}
		on, off := handGame(t, "fdn", files, seed, 1), handGame(t, "fdn", files, seed, 0)
		for i := 0; i < 500 && off.Pending() != nil; i++ {
			a, b := on.Pending(), off.Pending()
			n := len(b.Options)
			for _, o := range a.Options[n:] {
				if o.Kind != "activate" || a.Player != 0 {
					t.Fatalf("player %d has the extra option %+v", a.Player, o)
				}
			}
			if !reflect.DeepEqual(a.Options[:n], b.Options) || len(a.PaymentActions) != len(b.PaymentActions) {
				t.Fatalf("seed %d step %d: other options\n%+v\n%+v", seed, i, a.Options, b.Options)
			}
			for _, g := range []*Game{on, off} {
				if d := g.Pending(); len(d.PaymentActions) > 0 {
					submit(t, g, decision.Intent{Payment: &decision.PaymentSelection{ActionID: d.PaymentActions[0].ID, Plan: d.PaymentActions[0].Plans[0]}})
				} else {
					repairFirst(t, g)
				}
			}
			if !reflect.DeepEqual(position(on), position(off)) {
				t.Fatalf("seed %d step %d: other positions", seed, i)
			}
		}
	}
}

// TestHandTapForAnAskedCost: Frenzied Goblin attacks, and its owner picks which land pays the {R} it asks for. Only the lands that can
// pay it are offered, and the land picked is the one that is spent.
func TestHandTapForAnAskedCost(t *testing.T) {
	file := filepath.Join(t.TempDir(), "goblins.json")
	if err := os.WriteFile(file, []byte(`{"name": "goblins", "format": "limited", "cards": [{"name": "Frenzied Goblin", "count": 14},
		{"name": "Mountain", "count": 14}, {"name": "Island", "count": 12}]}`), 0o600); err != nil {
		t.Fatal(err)
	}
	// ask plays until seat 0 is asked with an untapped Island and two untapped Mountains.
	ask := func(hand uint8) *Game {
		g := handGame(t, "fdn", [2]string{file, file}, 3, hand)
		for range 600 {
			d := g.Pending()
			if d == nil {
				break
			}
			have := standing(g)
			switch {
			case d.Player == 0 && d.Options[0].Kind == "trigger_cost_pay" && have["Mountain"] >= 2 && have["Island"] >= 1:
				return g
			case d.Player == 0 && d.Kind == decision.KPriority && len(d.PaymentActions) > 0 && have["Frenzied Goblin"] == 0:
				a := d.PaymentActions[0]
				submit(t, g, decision.Intent{Payment: &decision.PaymentSelection{ActionID: a.ID, Plan: a.Plans[0]}})
			case d.Player == 0 && d.Kind == decision.KPriority && len(ofKind(d, "play_land")) > 0:
				pick(t, g, ofKind(d, "play_land")[0].Index)
			case d.Player == 0 && d.Kind == decision.KAttackers && len(d.Options) > 0:
				pick(t, g, 0)
			case d.Kind == decision.KPriority:
				pick(t, g, ofKind(d, "pass")[0].Index)
			default:
				repairFirst(t, g)
			}
		}
		t.Fatal("the goblin never asked")
		return nil
	}

	if n := len(ofKind(ask(0).Pending(), "activate")); n != 0 {
		t.Errorf("a seat without hand taps is offered %d", n)
	}
	g := ask(1)
	taps, was := ofKind(g.Pending(), "activate"), standing(g)
	for _, o := range taps {
		if o.Label != "Tap Mountain for mana" {
			t.Errorf("offered %q", o.Label)
		}
	}
	if len(taps) != was["Mountain"] {
		t.Fatalf("%d taps for %d Mountains", len(taps), was["Mountain"])
	}
	mine := taps[len(taps)-1].Obj // not the one the automatic payment takes
	pick(t, g, taps[len(taps)-1].Index)
	d := g.Pending()
	if d.Options[0].Kind != "trigger_cost_pay" || len(ofKind(d, "activate")) != 0 {
		t.Fatalf("after the tap: %+v", d)
	}
	pick(t, g, 0)
	now := standing(g)
	if untapped(g, mine) || now["Mountain"] != was["Mountain"]-1 || now["Island"] != was["Island"] || !reflect.ValueOf(g.Board().Players[0].Pool).IsZero() {
		t.Errorf("paid with %v before and %v after, pool %v", was, now, g.Board().Players[0].Pool)
	}
}

// standing counts seat 0's untapped permanents by name.
func standing(g *Game) map[string]int {
	n := map[string]int{}
	b := g.Board()
	for i := range b.Objs {
		if o := &b.Objs[i]; o.Zone == state.ZBattlefield && o.Controller == 0 && !o.Tapped {
			n[o.Face().Name]++
		}
	}
	return n
}

// TestHandTapFuzz plays games at random, with every tap and window a person can use, and replays each from its answers.
// HANDTAP_DECKS (a glob) and HANDTAP_SET play other decks; HANDTAP_GAMES is how many.
func TestHandTapFuzz(t *testing.T) {
	set, fs, games := "fdn", benchFiles(t), 12
	if glob := os.Getenv("HANDTAP_DECKS"); glob != "" {
		set, games = os.Getenv("HANDTAP_SET"), 400
		fs, _ = filepath.Glob(glob)
	}
	stats := map[string]int{}
	for seed := uint64(1); seed <= uint64(games); seed++ {
		r := seed * 7919
		rnd := func(n int) int {
			r = r*6364136223846793005 + 1442695040888963407
			return int(r>>33) % n
		}
		files := [2]string{fs[rnd(len(fs))], fs[rnd(len(fs))]}
		g := handGame(t, set, files, seed, 1)
		var answers []decision.Intent
		for i := 0; i < 1500 && g.Pending() != nil; i++ {
			d := g.Pending()
			in := decision.Intent{Seq: d.Seq, Player: d.Player}
			switch {
			case d.ManaPayment != nil:
				stats["window"]++
				o := d.Options[rnd(len(d.Options))]
				in.Choices = []int{o.Index}
				stats[o.Kind]++
			case d.Kind != decision.KPriority && len(ofKind(d, "activate")) > 0:
				taps := ofKind(d, "activate")
				stats["asked cost"]++
				if rnd(3) > 0 {
					in.Choices = []int{taps[rnd(len(taps))].Index}
					stats["asked cost tap"]++
				}
			case d.Kind == decision.KPriority:
				var ix []int
				for _, o := range d.Options {
					if o.Kind != "concede" && !(o.Kind == "activate" && rnd(4) > 0) {
						ix = append(ix, o.Index)
					}
				}
				if n := len(d.PaymentActions); n > 0 && rnd(3) > 0 {
					a := d.PaymentActions[rnd(n)]
					if d.Player == 0 && rnd(3) > 0 {
						in.Announce = &decision.AnnounceSelection{ActionID: a.ID}
						stats["announce"]++
					} else {
						in.Payment = &decision.PaymentSelection{ActionID: a.ID, Plan: a.Plans[0]}
					}
				} else {
					in.Choices = []int{ix[rnd(len(ix))]}
					stats[d.Options[in.Choices[0]].Kind]++
				}
			}
			if in.Choices == nil && in.Announce == nil && in.Payment == nil {
				repairFirst(t, g)
			} else if err := g.Submit(in); err != nil {
				t.Fatalf("seed %d: %v\n%+v\n%+v", seed, err, in, d)
			}
			if d.Player == 1 && (len(ofKind(d, "activate")) > 0 || d.ManaPayment != nil) {
				t.Fatal("seat 1 taps by hand")
			}
			if i%97 == 0 { // a fork must go on alone
				f := g.Fork().(*Game)
				if f.Pending() != nil {
					repairFirst(t, f)
				}
			}
		}
		answers = slices.Clone(g.Log().Intents)
		b := handGame(t, set, files, seed, 1)
		for _, in := range answers {
			if err := b.Submit(in); err != nil {
				t.Fatalf("seed %d: replay: %v", seed, err)
			}
		}
		if !reflect.DeepEqual(position(g), position(b)) {
			t.Fatalf("seed %d: the replay ended elsewhere", seed)
		}
	}
	t.Log(stats)
	for _, k := range []string{"window", "activate", "mana", decision.OptAutoFill, decision.OptUndoTap, decision.OptCancelCast} {
		if stats[k] == 0 {
			t.Errorf("no %s came up", k)
		}
	}
}

// arenaGame plays seat 0 to a priority with Arena of Glory, a Mountain and Firebrand Archer ({1}{R}, no haste) in hand, all untapped.
func arenaGame(t testing.TB) (g *Game, arena, archer state.ObjID) {
	t.Helper()
	file := filepath.Join(t.TempDir(), "arena.json")
	if err := os.WriteFile(file, []byte(`{"name": "arena", "format": "limited", "cards": [{"name": "Arena of Glory", "count": 8},
		{"name": "Mountain", "count": 14}, {"name": "Firebrand Archer", "count": 18}]}`), 0o600); err != nil {
		t.Fatal(err)
	}
	for seed := uint64(1); seed < 20; seed++ {
		g = handGame(t, "fdnblbmh3", [2]string{file, file}, seed, 1)
		for i := 0; i < 80 && g.Pending() != nil; i++ {
			d := g.Pending()
			if d.Player == 0 && d.Kind == decision.KPriority {
				for _, o := range ofKind(d, "activate") {
					if strings.HasPrefix(o.Label, "Exert Arena of Glory: add {R}{R}") {
						for _, a := range d.PaymentActions {
							return g, o.Obj, a.Cast.Object
						}
					}
				}
			}
			if land := ofKind(d, "play_land"); d.Kind == decision.KPriority && len(land) > 0 {
				pick(t, g, land[0].Index)
			} else {
				repairFirst(t, g)
			}
		}
	}
	t.Fatal("the exert was never offered")
	return nil, 0, 0
}

// TestHandTapArenaOfGlory: a person can exert Arena of Glory, before the cast and in the payment window, and the creature has haste.
// Expected from the card: "{R}, {T}, Exert this land: Add {R}{R}. If any of that mana is spent on a creature spell, it gains haste
// until end of turn."
func TestHandTapArenaOfGlory(t *testing.T) {
	exert := func(t *testing.T, g *Game, arena state.ObjID) int {
		t.Helper()
		for _, o := range g.Pending().Options {
			if o.Obj == arena && strings.HasPrefix(o.Label, "Exert") {
				return o.Index
			}
		}
		t.Fatalf("no exert in %+v", g.Pending().Options)
		return 0
	}
	resolve := func(t *testing.T, g *Game, archer state.ObjID) {
		t.Helper()
		for i := 0; i < 20 && g.Board().Obj(archer).Zone != state.ZBattlefield; i++ {
			pick(t, g, ofKind(g.Pending(), "pass")[0].Index)
		}
		o := g.Board().Obj(archer)
		if o.Zone != state.ZBattlefield || !g.HasKeyword(archer, "Haste") {
			t.Errorf("%v, haste %v", o.Zone, g.HasKeyword(archer, "Haste"))
		}
	}
	t.Run("before the cast", func(t *testing.T) {
		g, arena, archer := arenaGame(t)
		pick(t, g, exert(t, g, arena))
		n := 0
		for _, x := range g.Board().Players[0].Pool {
			n += int(x)
		}
		if n != 2 || untapped(g, arena) {
			t.Fatalf("after the exert: %d mana, untapped %v", n, untapped(g, arena))
		}
		for _, o := range ofKind(g.Pending(), "cast") {
			if o.Obj == archer {
				pick(t, g, o.Index) // the floating mana pays
				break
			}
		}
		resolve(t, g, archer)
	})
	t.Run("in the payment window", func(t *testing.T) {
		g, arena, archer := arenaGame(t)
		for _, a := range g.Pending().PaymentActions {
			if a.Cast.Object == archer {
				submit(t, g, decision.Intent{Announce: &decision.AnnounceSelection{ActionID: a.ID}})
				break
			}
		}
		start := position(g)
		pick(t, g, exert(t, g, arena))
		if w := g.Pending().ManaPayment; w != nil {
			pick(t, g, ofKind(g.Pending(), decision.OptUndoTap)[0].Index)
			if !reflect.DeepEqual(position(g), start) {
				t.Error("undo did not restore the position")
			}
			t.Fatalf("the exert paid only a part: %+v", w)
		}
		resolve(t, g, archer)
	})
}

// TestOwedPhyrexian: {1}{B/P}{B/P} (Dismember, or a spell beside K'rrik) owes two {B} until black mana floats, and {2/W} two generic
// until white does.
func TestOwedPhyrexian(t *testing.T) {
	c := kop.ManaCost{Generic: 1}
	c.Pips[kop.B] = 2
	c = c.BlackPhyrexian()
	var pool [kop.NumManaKinds]uint8
	if o := owedOf(&c, pool); o.Generic != 1 || o.Mana[kop.B] != 2 {
		t.Errorf("empty pool: %+v", o)
	}
	pool[kop.B], pool[kop.G] = 1, 1
	if o := owedOf(&c, pool); o.Generic != 0 || o.Mana[kop.B] != 1 {
		t.Errorf("{B}{G}: %+v", o)
	}
	two := kop.ManaCost{Tb: kop.W + 1}
	two.Hyb[0] = kop.HybTwobrid
	pool = [kop.NumManaKinds]uint8{}
	if o := owedOf(&two, pool); o.Generic != 2 {
		t.Errorf("{2/W}: %+v", o)
	}
	pool[kop.W] = 1
	if o := owedOf(&two, pool); total(o) != 0 {
		t.Errorf("{2/W} with {W}: %+v", o)
	}
}

// TestFormatMana: the view prices a hand card whose cost a static changed: Dismember, {1}{B/P}{B/P}, named by Disruptor Flute, and
// Ulalek's {C/W}. Both crashed the game's board.
func TestFormatMana(t *testing.T) {
	c := kop.ManaCost{Generic: 4}
	c.Pips[kop.B] = 2
	flute := formatMana(c.BlackPhyrexian())
	ulalek := kop.ManaCost{HybOrd: 1}
	ulalek.Hyb[0] = 1<<kop.W | 1<<kop.C
	for got, want := range map[string]string{flute: "4 BP BP", formatMana(ulalek): "C/W"} {
		if got != want {
			t.Errorf("%q, want %q", got, want)
		}
	}
}
