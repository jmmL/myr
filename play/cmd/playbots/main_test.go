package main

import (
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/bots"
	"github.com/adams-shaun/gorge/bots/gonet"
	"github.com/adams-shaun/gorge/bots/policynet"
	"github.com/adams-shaun/gorge/bots/searchprobe"
	"github.com/adams-shaun/gorge/bots/searchseat"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/seat"
)

func TestParseArgsAndSpecs(t *testing.T) {
	tmp := t.TempDir()
	netA := filepath.Join(tmp, "a.dzgw")
	netB := filepath.Join(tmp, "b.dzgw")
	if err := os.WriteFile(netA, []byte("stub"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(netB, []byte("stub"), 0o644); err != nil {
		t.Fatal(err)
	}

	args := []string{
		"-default-net-decks", "/tmp/fdn",
		"--default-net-belief=/tmp/fdn-belief",
		"-netbot", "gym-bot=" + netA + ",sims=64,cpuct=0.25,topk=8",
		"--netbot=raw-bot=" + netB + ",prior_only=true,demo=true",
		"-netbot", "nonet=none,decks=/tmp/other,belief_pool=/tmp/pool.tsv",
		"-vsbot",
		"-tables", "0",
		"-sb-agent", "ext=/bin/true",
	}

	parsed, err := parseArgs(args)
	if err != nil {
		t.Fatalf("parseArgs failed: %v", err)
	}
	if len(parsed.specs) != 3 {
		t.Fatalf("got %d specs, want 3", len(parsed.specs))
	}

	s0 := parsed.specs[0]
	if s0.name != "gym-bot" || s0.netPath != netA || s0.sims != 64 || s0.cpuct != 0.25 || s0.topk != 8 || s0.decks != "/tmp/fdn" || s0.belief != "/tmp/fdn-belief" || s0.demoTable || s0.priorOnly {
		t.Fatalf("unexpected spec 0: %+v", s0)
	}

	s1 := parsed.specs[1]
	if s1.name != "raw-bot" || s1.netPath != netB || !s1.priorOnly || !s1.demoTable {
		t.Fatalf("unexpected spec 1: %+v", s1)
	}

	s2 := parsed.specs[2]
	if s2.name != "nonet" || s2.netPath != "none" || s2.decks != "/tmp/other" || s2.belief != "/tmp/fdn-belief" || s2.beliefPool != "/tmp/pool.tsv" {
		t.Fatalf("unexpected spec 2: %+v", s2)
	}

	wantTail := []string{"-vsbot", "-tables", "0", "-sb-agent", "ext=/bin/true"}
	gotTail := parsed.gorgedArgs[len(parsed.gorgedArgs)-len(wantTail):]
	if !reflect.DeepEqual(gotTail, wantTail) {
		t.Fatalf("passthrough tail %v, want %v", gotTail, wantTail)
	}
}

func TestParseNetBotSpecValidation(t *testing.T) {
	tmp := t.TempDir()
	net := filepath.Join(tmp, "m.dzgw")
	if err := os.WriteFile(net, []byte("stub"), 0o644); err != nil {
		t.Fatal(err)
	}

	cases := []struct {
		name string
		args []string
		want string
	}{
		{
			name: "bad name",
			args: []string{"-default-net-decks", "/d", "-netbot", "Bad_Name=" + net},
			want: "invalid policy name",
		},
		{
			name: "duplicate name",
			args: []string{"-default-net-decks", "/d", "-netbot", "bot-a=" + net, "-netbot", "bot-a=" + net},
			want: "duplicate policy name",
		},
		{
			name: "none with prior_only",
			args: []string{"-default-net-decks", "/d", "-netbot", "bot-a=none,prior_only=true"},
			want: "prior_only=true cannot be used with net=none",
		},
		{
			name: "bad topk 1",
			args: []string{"-default-net-decks", "/d", "-netbot", "bot-a=" + net + ",topk=1"},
			want: "topk must be 0 or >= 2",
		},
		{
			name: "missing decks",
			args: []string{"-netbot", "bot-a=" + net},
			want: "decks directory is required",
		},
		{
			name: "missing file",
			args: []string{"-default-net-decks", "/d", "-netbot", "bot-a=" + filepath.Join(tmp, "missing.dzgw")},
			want: "no such file",
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			_, err := parseArgs(tc.args)
			if err == nil || !strings.Contains(strings.ToLower(err.Error()), strings.ToLower(tc.want)) {
				t.Fatalf("got err=%v, want substring %q", err, tc.want)
			}
		})
	}
}

func TestLoadRepoCheckpoints(t *testing.T) {
	repoRoot := filepath.Clean(filepath.Join("..", "..", ".."))
	cardsDir := filepath.Join(repoRoot, "gorge-up", ".cards")
	decksDir := filepath.Join(repoRoot, "gorge-up", "dirac", "testdata", "bench", "fdn")
	gymNet := filepath.Join(repoRoot, "runs", "gym", "short-1h", "gens", "g001", "model.dzgw")
	dzNet := filepath.Join(repoRoot, "runs", "local-e1", "versions", "player", "v0004", "model.dzgw")

	for _, p := range []string{cardsDir, decksDir, gymNet, dzNet} {
		if _, err := os.Stat(p); err != nil {
			t.Skipf("repo asset %s missing (%v); skipping integration checkpoint test", p, err)
		}
	}

	reg, err := cards.SharedCorpus(cardsDir)
	if err != nil {
		t.Fatalf("SharedCorpus: %v", err)
	}

	entries, err := os.ReadDir(decksDir)
	if err != nil {
		t.Fatal(err)
	}
	var beliefDecks [][]*cards.Card
	for _, e := range entries {
		if !strings.HasSuffix(e.Name(), ".json") {
			continue
		}
		_, d, err := deck.Load(reg, filepath.Join(decksDir, e.Name()))
		if err != nil {
			continue
		}
		beliefDecks = append(beliefDecks, d)
		if len(beliefDecks) == 4 {
			break
		}
	}
	belief, err := searchprobe.NewBelief(beliefDecks)
	if err != nil {
		t.Fatalf("NewBelief: %v", err)
	}

	gymModel, err := gonet.Model(gymNet)
	if err != nil {
		t.Fatalf("gonet.Model(%s): %v", gymNet, err)
	}
	dzModel, err := gonet.Model(dzNet)
	if err != nil {
		t.Fatalf("gonet.Model(%s): %v", dzNet, err)
	}

	tests := []struct {
		name      string
		spec      netBotSpec
		model     *policynet.Model
		netPath   string
	}{
		{
			name:    "gym-92-mcts",
			spec:    netBotSpec{name: "gym-short", sims: 50, cpuct: 0.5, topk: 6},
			model:   gymModel,
			netPath: gymNet,
		},
		{
			name:    "dz-68-mcts",
			spec:    netBotSpec{name: "dz-e1", sims: 50, cpuct: 0.25, topk: 6},
			model:   dzModel,
			netPath: dzNet,
		},
		{
			name:    "gym-prior-only",
			spec:    netBotSpec{name: "gym-raw", sims: 100, cpuct: 0.5, topk: 6, priorOnly: true},
			model:   gymModel,
			netPath: gymNet,
		},
		{
			name:    "nonet-mcts",
			spec:    netBotSpec{name: "az-nonet", sims: 50, cpuct: 0.5, topk: 6},
			model:   nil,
			netPath: "none",
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			info := buildNetBotInfo(tc.spec, tc.netPath)
			if !info.ClosedLists {
				t.Fatalf("ClosedLists must be true so gorged allows human games")
			}
			if !info.Search || !info.Env {
				t.Fatalf("Search and Env must be true (got Search=%v Env=%v)", info.Search, info.Env)
			}
			s, err := newNetBotSeat(tc.spec, tc.model, belief, bots.Options{
				Seed:        1,
				AutoPayMana: true,
				Deps:        bots.Deps{Cards: reg},
			})
			if err != nil {
				t.Fatalf("newNetBotSeat: %v", err)
			}
			pc, ok := s.(seat.PaymentPlanConsumer)
			if !ok || !pc.WantsPaymentActions() {
				t.Fatalf("seat must consume payment plans under AutoPayMana")
			}
			cl, ok := s.(searchseat.ClosedListSeat)
			if !ok || cl.SearchBelief() == nil {
				t.Fatalf("seat must expose non-nil SearchBelief")
			}
		})
	}
}
