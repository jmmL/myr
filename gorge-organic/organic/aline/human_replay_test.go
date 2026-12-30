package aline

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/engine/view"
	"github.com/adams-shaun/gorge/organic"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// TestHumanCard replays an arena recording (ALINE_REC) and, at each of seat 0's priority decisions while it holds
// ALINE_CARD, prints the options, payment actions, its untapped lands and the creatures on the battlefield.
func TestHumanCard(t *testing.T) {
	root, rec, card := os.Getenv("ALINE_ROOT"), os.Getenv("ALINE_REC"), os.Getenv("ALINE_CARD")
	if root == "" || rec == "" || card == "" {
		t.Skip("ALINE_ROOT / ALINE_REC / ALINE_CARD not set")
	}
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
	ar, err := organic.NewArena(organic.ArenaConfig{Deck: filepath.Join(root, "draft-zero/data/gorge/decks/FDN_top_00004_RG.json"),
		Belief: 28366, BeliefPool: filepath.Join(root, "draft-zero/data/gorge/pool.tsv"),
		CardsDir: filepath.Join(root, "gorge-organic/.cards")}, nil)
	if err != nil {
		t.Fatal(err)
	}
	if os.Getenv("ALINE_NOEXTRA") == "" {
		adapter.ExtraDecks = ar.Belief()
	}
	defer func() { adapter.ExtraDecks = nil }()
	reg := testutil.CorpusRegistry(t)
	e, _ := adapter.New([]string{"fdn"}, reg, dirac.SurfaceAutopay)
	var decks [][]*cards.Card
	for _, id := range meta.Decks {
		_, d, _ := deck.Load(reg, filepath.Join("..", "..", "dirac", "testdata", "bench", "fdn", id+".json"))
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
		if d.Player == 0 && d.Kind == decision.KPriority {
			v := view.Project(g.Board(), g.Chars(), 0, d)
			has := false
			for _, c := range v.Players[0].Hand {
				has = has || c.Name == card || card == "*"
			}
			if has {
				var opts, lands, crs []string
				for _, o := range d.Options {
					opts = append(opts, o.Kind+":"+o.Label+"/"+o.Mode)
				}
				for _, pa := range d.PaymentActions {
					opts = append(opts, "PAY:"+pa.Label)
				}
				for p := range v.Players {
					for _, c := range v.Players[p].Battlefield {
						switch {
						case p == 0 && strings.Contains(c.Types, "Land"):
							lands = append(lands, c.Name+map[bool]string{true: "(tapped)", false: ""}[c.Tapped])
						case strings.Contains(c.Types, "Creature"):
							crs = append(crs, c.Name+map[bool]string{true: "(tapped)", false: ""}[c.Tapped])
						}
					}
				}
				g.Picks(nil, false, nil)
				ks, kd := g.PickPosition()
				var pj dirac.Projection
				ks.Project(&pj)
				var kopts []string
				for k := 0; k < int(kd.N); k++ {
					a := kd.Options[k]
					name := "-"
					if a.Kind() != dirac.AkPass {
						name = g.Table().CardName(pj.Objs[a.Source()].Card)
					}
					kopts = append(kopts, fmt.Sprintf("%d:%s/m%d", a.Kind(), name, a.Mode()))
				}
				t.Logf("  kernel options %v", kopts)
				t.Logf("intent %d turn %d step %v: lands %v | creatures %v | options %v", i, v.Turn, v.Step, lands, crs, opts)
				for j, o := range d.Options {
					if o.Kind == "cast" && o.Mode != "" { // try the special cast on a fork: what is asked next, what gets paid
						f := g.Fork().(*adapter.Game)
						err := f.Submit(decision.Intent{Seq: d.Seq, Player: 0, Choices: []int{j}})
						nd := f.Pending()
						fv := view.Project(f.Board(), f.Chars(), 0, nd)
						var tapped []string
						for _, c := range fv.Players[0].Battlefield {
							if strings.Contains(c.Types, "Land") && c.Tapped {
								tapped = append(tapped, c.Name)
							}
						}
						var next []string
						if nd != nil {
							for _, o2 := range nd.Options {
								next = append(next, o2.Kind+":"+o2.Label)
							}
						}
						t.Logf("  fork %q: err %v; tapped lands after %v; next %v %v", o.Label, err, tapped, nd.Kind, next)
					}
				}
			}
		}
		if err := g.Submit(in); err != nil {
			t.Fatalf("intent %d: %v", i, err)
		}
	}
}
