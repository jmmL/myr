package organic

import (
	"bufio"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// TestProbeHuman replays an arena recording and, at the bot's decisions on the turns PROBE_TURNS lists, re-asks the
// arena's model + play-out search (the same Arena settings as play/play-aline.sh) and prints, for every kernel step
// of the answer: the model's value at the root, each candidate's prior (the policy's probability) and the search's
// mean score (win chance from the play-outs, with its standard error and count), and which it would pick.
//
//	PROBE_ROOT=<mtg-rl> PROBE_REC=<play/data-aline/gNN/1> PROBE_DECKS=<play/decks-aline> PROBE_CKPT=<.pt>
//	PROBE_GONET=<.orgw> PROBE_TURNS=19,20,22 [PROBE_SEEDS=5] [PROBE_FULL=1] go test -v -run TestProbeHuman ./organic
func TestProbeHuman(t *testing.T) {
	root, rec := os.Getenv("PROBE_ROOT"), os.Getenv("PROBE_REC")
	if root == "" || rec == "" {
		t.Skip("PROBE_ROOT / PROBE_REC not set")
	}
	turns := map[int]bool{}
	for _, s := range strings.Split(os.Getenv("PROBE_TURNS"), ",") {
		if n, err := strconv.Atoi(strings.TrimSpace(s)); err == nil {
			turns[n] = true
		}
	}
	seeds, _ := strconv.Atoi(os.Getenv("PROBE_SEEDS"))
	seeds = max(seeds, 1)
	pm, err := StartPipeModel(root, filepath.Join(root, "draft-zero/.venv/bin/python"), "organic/arena_model.py",
		"--ckpt", os.Getenv("PROBE_CKPT"))
	if err != nil {
		t.Fatal(err)
	}
	defer pm.Close()
	mk := func(stopZ, stopEq float64) *Arena {
		ar, err := NewArena(ArenaConfig{Deck: filepath.Join(root, "draft-zero/data/gorge/decks/FDN_top_00004_RG.json"),
			Belief: 28366, BeliefPool: filepath.Join(root, "draft-zero/data/gorge/pool.tsv"),
			CardsDir: filepath.Join(root, "gorge-organic/.cards"), Playout: 144, GoNet: os.Getenv("PROBE_GONET"),
			GoThreads: 2, StopZ: stopZ, StopEq: stopEq, StopStep: 8}, pm)
		if err != nil {
			t.Fatal(err)
		}
		return ar
	}
	arenas := []struct {
		name string
		ar   *Arena
	}{{"arena (cheap search)", mk(2, 0.005)}}
	if os.Getenv("PROBE_FULL") != "" {
		arenas = append(arenas, struct {
			name string
			ar   *Arena
		}{"full 144 play-outs", mk(0, 0)})
	}
	adapter.ExtraDecks = arenas[0].ar.Belief()
	defer func() { adapter.ExtraDecks = nil }()

	var meta struct {
		Seed      uint64   `json:"seed"`
		Names     []string `json:"names"`
		Decks     []string `json:"decks"`
		Mulligans int      `json:"mulligans"`
	}
	b, _ := os.ReadFile(rec + ".json")
	json.Unmarshal(b, &meta)
	var ins []decision.Intent
	f, _ := os.Open(rec + ".intents")
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	for sc.Scan() {
		var in decision.Intent
		json.Unmarshal(sc.Bytes(), &in)
		ins = append(ins, in)
	}
	reg := testutil.CorpusRegistry(t)
	e, _ := adapter.New([]string{"fdn"}, reg, dirac.SurfaceAutopay)
	var decks [][]*cards.Card
	for _, id := range meta.Decks {
		_, d, err := deck.Load(reg, filepath.Join(os.Getenv("PROBE_DECKS"), id+".json"))
		if err != nil {
			t.Fatal(err)
		}
		decks = append(decks, d)
	}
	gm, err := e.New(game.Config{Seed: meta.Seed, Names: meta.Names, Decks: decks, Mulligans: meta.Mulligans})
	if err != nil {
		t.Fatal(err)
	}
	g := gm.(*adapter.Game)
	for i, in := range ins {
		d := g.Pending()
		if d == nil {
			t.Fatalf("intent %d: no decision", i)
		}
		turn := -1
		if d.Player == 1 && len(d.Options) > 1 && g.Picks(nil, false, nil) != nil {
			st0, _ := g.PickPosition()
			turn = st0.Turn()
		}
		if turns[turn] {
			fmt.Printf("\n##### intent %d turn %d %s %q (played: %v)\n", i, turn, d.Kind, d.Prompt, played(d, in))
			for _, a := range arenas {
				for s := 0; s < seeds; s++ {
					probeAnswer(t, a.name, a.ar, g, d, uint64(1000+s))
				}
			}
		}
		if err := g.Submit(in); err != nil {
			t.Fatalf("intent %d: %v", i, err)
		}
	}
}

func played(d *decision.Decision, in decision.Intent) string {
	var out []string
	for _, c := range in.Choices {
		if c >= 0 && c < len(d.Options) {
			out = append(out, d.Options[c].Label)
		}
	}
	return strings.Join(out, " + ")
}

// probeAnswer walks d's kernel steps on a fork as aline.Seat.answer does, printing the search at each step.
func probeAnswer(t *testing.T, name string, ar *Arena, live *adapter.Game, d *decision.Decision, seed uint64) {
	g := live.Fork().(*adapter.Game)
	ag, err := ar.NewGame(g.Table(), 1, seed)
	if err != nil {
		t.Fatal(err)
	}
	multi := d.Min != 1 || d.Max != 1
	var chosen, rest []int
	closed := false
	label := func(p adapter.Pick) string {
		switch {
		case p.Choice == adapter.PickDone:
			return "DONE"
		case p.Choice >= 0 && p.Choice < len(d.Options):
			return d.Options[p.Choice].Label
		case p.Choice <= adapter.PickPaid:
			if k := adapter.PickPaid - p.Choice; k < len(d.PaymentActions) {
				return "cast " + d.PaymentActions[k].Label
			}
		}
		return fmt.Sprintf("pick%d", p.Choice)
	}
	for step := 0; step < 4*len(d.Options)+8; step++ {
		picks := g.Picks(chosen, closed, rest)
		if picks == nil {
			break
		}
		st, kd := g.PickPosition()
		act, err := ag.Pick(st, kd)
		if err != nil {
			t.Fatal(err)
		}
		po := ag.z.po
		v := ar.e.sb.Value[0]
		lab := map[dirac.Action]string{}
		for j := 0; j < int(kd.N) && j < len(picks); j++ {
			lab[kd.Options[j]] = label(picks[j])
		}
		fmt.Printf("  [%s seed %d] step %d: model's own win chance %.3f; candidates:\n", name, seed, step, (v+1)/2)
		mx := math.Inf(-1)
		for _, p := range po.prior {
			mx = max(mx, p)
		}
		z := 0.0
		for _, p := range po.prior {
			z += math.Exp(p - mx)
		}
		C := len(po.acts)
		for c, a := range po.acts {
			n := po.qn[c]
			q, se := math.NaN(), math.NaN()
			if n > 0 {
				q = po.qsum[c] / float64(n)
				var ss float64
				m := 0
				for k := 0; k*C+c < len(po.wv); k++ {
					if x := po.wv[k*C+c]; x >= 0 {
						ss += (x - q) * (x - q)
						m++
					}
				}
				if m > 1 {
					se = math.Sqrt(ss / float64(m-1) / float64(m))
				} else if len(po.wv) == 0 { // full search: per-job values in po.val, candidate jb % C
					ss, m = 0, 0
					for jb := c; jb < len(po.val); jb += C {
						if po.got[jb] {
							ss += (po.val[jb] - q) * (po.val[jb] - q)
							m++
						}
					}
					if m > 1 {
						se = math.Sqrt(ss / float64(m-1) / float64(m))
					}
				}
			}
			mark := " "
			if a == act {
				mark = "*"
			}
			fmt.Printf("    %s %-40s prior %.3f  score %.3f ± %.3f  (n %d)\n", mark, lab[a], math.Exp(po.prior[c]-mx)/z, q, se, n)
		}
		j := -1
		for i := 0; i < int(kd.N); i++ {
			if kd.Options[i] == act {
				j = i
			}
		}
		p := picks[j]
		switch {
		case p.Choice == adapter.PickDone:
			closed = true
		case p.Choice >= 0 && closed:
			rest = append(rest, p.Choice)
		case p.Choice >= 0:
			chosen = append(chosen, p.Choice)
		default:
			return
		}
		if !multi {
			return
		}
	}
}
