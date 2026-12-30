package main

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/oracle"
)

// TestStepsAndGamesOut: -steps reports what it checked, and -games-out has one
// line for each pair asked for.
func TestStepsAndGamesOut(t *testing.T) {
	path := filepath.Join(t.TempDir(), "games.tsv")
	code, stdout, stderr := runKFuzz(t, "-synth", "std-mh3", "-pairs", "3", "-seed", "5", "-shrink", "0", "-keep-going", "-steps", "-games-out", path)
	if code != 0 || !strings.Contains(stdout, "positions held against the rules") || strings.Contains(stdout, "NOTHING WAS CHECKED") {
		t.Fatalf("exit %d\n%s\n%s", code, stdout, stderr)
	}
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	lines := strings.Split(strings.TrimSpace(string(b)), "\n")
	if len(lines) != 3 {
		t.Fatalf("%d lines: %q", len(lines), lines)
	}
	for _, l := range lines {
		if f := strings.Split(l, "\t"); len(f) != 7 || f[3] != "completed" && f[3] != skipRefusedPair && f[3] != "stopped" {
			t.Errorf("line %q", l)
		}
	}
}

func TestGameOutcome(t *testing.T) {
	for _, c := range []struct {
		p         played
		what, why string
	}{
		{played{hang: true}, "hang", ""},
		{played{skip: &cardset.RefusedError{Card: "X"}}, skipRefusedCard, "X"},
		{played{skip: &cardset.InteractionRefusal{Reason: "r", Cards: []string{"X", "Y"}}}, skipRefusedPair, "X, Y"},
		{played{skip: errors.New("no file")}, skipError, "no file"},
		{played{err: errors.New("no pool")}, skipError, "no pool"},
		{played{res: oracle.Result{Div: &oracle.Divergence{What: "steps", Field: "rule"}}}, "differs", "steps rule"},
		{played{res: oracle.Result{Stall: "turns"}}, "stopped", "turns"},
		{played{}, "stopped", "no result"},
		{played{res: oracle.Result{Over: true}}, "completed", ""},
	} {
		if what, why := gameOutcome(&c.p); what != c.what || !strings.Contains(why, c.why) {
			t.Errorf("%+v is %q, %q; want %q, %q", c.p, what, why, c.what, c.why)
		}
	}
}
