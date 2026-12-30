package organic

import (
	"bufio"
	"encoding/json"
	"math"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

func readCuts(t *testing.T, file string) (out []CutGame) {
	t.Helper()
	f, err := os.Open(file)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	sc.Buffer(nil, 1<<24)
	for sc.Scan() {
		var g CutGame
		if err := json.Unmarshal(sc.Bytes(), &g); err != nil {
			t.Fatal(err)
		}
		out = append(out, g)
	}
	return out
}

// TestCutGames: random games that end without a winner are counted by cause and recorded, each record plays to the same end
// again, and recording changes no game.
func TestCutGames(t *testing.T) {
	resetPanicCounts(t)
	dir := t.TempDir()
	deck := func(name, cards string) string {
		p := filepath.Join(dir, name+".json")
		if err := os.WriteFile(p, []byte(`{"name":"`+name+`","format":"limited","cards":[`+cards+`]}`), 0o644); err != nil {
			t.Fatal(err)
		}
		return p
	}
	decks := []string{
		mirrorDeck298(t), // stops at a full battlefield
		deck("draws", `{"name":"Slagstorm","count":16},{"name":"Mountain","count":24}`), // both players lose at once
		// a pair that the engine refuses (comboanymix); once it plays, any other refused pair will do
		deck("forager", `{"name":"Thornvault Forager","count":4},{"name":"Forest","count":36}`),
		deck("baylen", `{"name":"Baylen, the Haymaker","count":4},{"name":"Forest","count":36}`),
	}
	play := func(file string) (string, Stats) {
		trace := filepath.Join(t.TempDir(), "trace")
		var deals []Deal
		for g := 0; g < 24; g++ {
			deals = append(deals, Deal{A: g % 2, B: g % 2, Seed: uint64(3550 + g), Learner: -1})
		}
		deals = append(deals, Deal{A: 2, B: 3, Seed: 1, Learner: -1})
		e, b := newTestEnv(t, Config{Set: "fdnblbmh3", Batch: 2, Decks: decks, Deals: deals, Mulligans: 2, Opp: OppSelf, MaxDecisions: 90, Workers: 1,
			AllOptions: true, OppAllOptions: true, KeepHand: []bool{true, true}, PanicStopFrac: -1,
			MoveTrace: trace, CutGames: file, CutMeta: json.RawMessage(`{"engine":"x"}`)})
		steps := 0
		e.applyHook = func(int) {
			if steps++; steps == 700 {
				panic("test panic")
			}
		}
		acts, rng := make([]int32, 2), uint64(1)
		for b.Active[0] != 0 || b.Active[1] != 0 {
			for i := range acts {
				rng = splitmix(rng)
				acts[i] = int32(rng % uint64(max(b.NOpt[i], 1)))
			}
			if err := e.Step(acts); err != nil {
				t.Fatal(err)
			}
		}
		raw, err := os.ReadFile(trace)
		if err != nil {
			t.Fatal(err)
		}
		return string(raw), e.Stats()
	}
	file := filepath.Join(dir, "cut.jsonl")
	with, st := play(file)
	without, st0 := play("")
	if with != without || st.CutWhy != st0.CutWhy {
		t.Fatal("recording changed the games or their counts")
	}
	var why map[string]int64
	if err := json.Unmarshal([]byte(st.CutWhy), &why); err != nil {
		t.Fatal(err)
	}
	got, by := map[string]int64{}, map[string]int64{}
	for _, g := range readCuts(t, file) {
		k := g.Cause
		if g.Why != "" {
			k += ": " + g.Why
		}
		got[k]++
		by[g.Cause]++
		if string(g.Meta) != `{"engine":"x"}` || g.End.Moves != len(g.Moves) {
			t.Fatalf("%s: meta %s, %d moves, end %+v", k, g.Meta, len(g.Moves), g.End)
		}
		cause, reason, end, err := ReplayCut(&g)
		if g.Cause == "panic" { // the test's own: the game itself goes on
			if err != nil || cause != "ongoing" {
				t.Fatalf("%s: replayed to %q %v", k, cause, err)
			}
			continue
		}
		if err != nil || cause != g.Cause || reason != g.Why || end != g.End {
			t.Fatalf("%s %+v: replayed to %q %q %+v %v", k, g.End, cause, reason, end, err)
		}
		if g.Cause == "decisions" { // a longer game goes on, and a wrong move is noticed
			g.MaxDecisions++
			if cause, _, _, err = ReplayCut(&g); err != nil || cause != "ongoing" {
				t.Fatalf("over the limit: %q %v", cause, err)
			}
			g.Moves[0] = math.MaxUint32
			if _, _, _, err = ReplayCut(&g); err == nil {
				t.Fatal("a move that is not offered was played")
			}
		}
	}
	if !reflect.DeepEqual(got, why) {
		t.Fatalf("recorded %v, counted %v", got, why)
	}
	if by["panic"] != 1 || by["refused"] != 1 || by["limit"] == 0 || by["draw"] == 0 || by["decisions"] == 0 ||
		by["rule"] != st.RuleStops || by["draw"]+by["rule"]+by["limit"] != st.Draws || by["limit"] != st.CapStops || by["decisions"]+by["panic"] != st.Truncated || by["refused"] != st.BadDeals {
		t.Fatalf("by cause %v; %d truncated, %d and %d stops, %d refused", by, st.Truncated, st.RuleStops, st.CapStops, st.BadDeals)
	}
	t.Log(st.CutWhy)
}

// TestCutKeep: the file is bounded, the counts are not.
func TestCutKeep(t *testing.T) {
	e := &Env{cfg: Config{CutGames: "x"}}
	kept := 0
	for k := 0; k < 10; k++ {
		if e.cutKeep("refused", "a", maxCutRefused) {
			kept++
		}
	}
	for k := 0; k < 2*maxCutWhy; k++ {
		e.cutKeep("panic", strings.Repeat("p", k+1), maxCutSame)
	}
	if kept != maxCutRefused || e.cut.count["refused: a"] != 10 || len(e.cut.count) > maxCutWhy+1 || e.cut.count["panic: other"] == 0 {
		t.Fatalf("kept %d, %d reasons, %d others", kept, len(e.cut.count), e.cut.count["panic: other"])
	}
}
