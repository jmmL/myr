package aline

import (
	"math/rand/v2"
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
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// TestCardProbe plays random games of deck ALINE_PROBE_DECK against itself and, whenever seat 0 holds ALINE_CARD at
// priority, counts the engine's cast offers of it by mode (0 plain, 1 kicked) against the untapped lands.
func TestCardProbe(t *testing.T) {
	card, id := os.Getenv("ALINE_CARD"), os.Getenv("ALINE_PROBE_DECK")
	if card == "" || id == "" {
		t.Skip("ALINE_CARD / ALINE_PROBE_DECK not set")
	}
	reg := testutil.CorpusRegistry(t)
	_, d, err := deck.Load(reg, filepath.Join("..", "..", "dirac", "testdata", "bench", "fdn", id+".json"))
	if err != nil {
		t.Fatal(err)
	}
	e, _ := adapter.New([]string{"fdn"}, reg, dirac.SurfaceAutopay)
	seen := map[[2]int][2]int{} // untapped lands -> [held, kicked offered]
	dump := 0
	for seed := uint64(1); seed <= 300; seed++ {
		gm, err := e.New(game.Config{Seed: seed, Names: []string{id, id}, Decks: [][]*cards.Card{d, d}, Mulligans: 2})
		if err != nil {
			t.Fatal(err)
		}
		g := gm.(*adapter.Game)
		r := rand.New(rand.NewPCG(seed, 7))
		for step := 0; step < 3000; step++ {
			pd := g.Pending()
			if pd == nil {
				break
			}
			if pd.Player == 0 && pd.Kind == decision.KPriority {
				v := view.Project(g.Board(), g.Chars(), 0, pd)
				has := false
				for _, c := range v.Players[0].Hand {
					has = has || c.Name == card
				}
				if has {
					n, w, cr := 0, 0, 0
					for _, c := range v.Players[0].Battlefield {
						if strings.Contains(c.Types, "Land") && !c.Tapped {
							n++
							if c.Name == "Plains" {
								w++
							}
						}
						if strings.Contains(c.Types, "Creature") {
							cr++
						}
					}
					if w < 2 {
						n = -1
					}
					g.Picks(nil, false, nil)
					ks, kd := g.PickPosition()
					var pj dirac.Projection
					ks.Project(&pj)
					kick := 0
					for k := 0; k < int(kd.N); k++ {
						a := kd.Options[k]
						if a.Kind() == dirac.AkCast && g.Table().CardName(pj.Objs[a.Source()].Card) == card && a.Mode() == 1 {
							kick = 1
						}
					}
					if dump < 2 && kick == 1 && cr > 0 {
						dump++
						var ls []string
						for _, c := range v.Players[0].Battlefield {
							ls = append(ls, c.Name+"|"+c.Types+map[bool]string{true: "(T)"}[c.Tapped])
						}
						for _, o := range pd.Options {
							ls = append(ls, "OPT:"+o.Kind+":"+o.Label)
						}
						for _, pa := range pd.PaymentActions {
							ls = append(ls, "PAY:"+pa.Label)
						}
						for i, o := range pd.Options {
							if o.Kind == "cast" && o.Label == card {
								f := g.Fork().(*adapter.Game)
								if err := f.Submit(decision.Intent{Seq: pd.Seq, Player: 0, Choices: []int{i}}); err == nil {
									for h := 0; h < 3; h++ {
										nd := f.Pending()
										if nd == nil || nd.Player != 0 {
											break
										}
										var os2 []string
										for _, o2 := range nd.Options {
											os2 = append(os2, o2.Kind+":"+o2.Label)
										}
										t.Logf("  after cast, step %d: %s %q min %d max %d %v", h, nd.Kind, nd.Prompt, nd.Min, nd.Max, os2)
										fb, err := fallback(f.Fork().(*adapter.Game), nd)
										if err != nil || f.Submit(fb) != nil {
											break
										}
									}
								}
							}
						}
						t.Logf("n=%d w=%d cr=%d kick=%d %v", n, w, cr, kick, ls)
					}
					x := seen[[2]int{min(n, 6), 0}]
					x[0]++
					x[1] += kick
					seen[[2]int{min(n, 6), 0}] = x
				}
			}
			if pd.Player == 0 && pd.Kind == decision.KPriority && os.Getenv("ALINE_PROBE_DUMP") != "" && len(seen) > 0 {
			}
			var in decision.Intent
			ok := false
			if len(pd.Options) > 0 && pd.Min <= 1 && pd.Max >= 1 {
				for try := 0; try < 4 && !ok; try++ {
					j := r.IntN(len(pd.Options))
					if k := pd.Options[j].Kind; k == "concede" || k == "pass" && try < 3 && len(pd.Options) > 2 {
						continue
					}
					in = decision.Intent{Seq: pd.Seq, Player: pd.Player, Choices: []int{j}}
					f := g.Fork().(*adapter.Game)
					ok = pd.Validate(in) == nil && f.Submit(in) == nil
				}
			}
			if !ok {
				if in, err = fallback(g.Fork().(*adapter.Game), pd); err != nil {
					t.Fatalf("seed %d: %v", seed, err)
				}
			}
			if err := g.Submit(in); err != nil {
				t.Fatalf("seed %d: %v", seed, err)
			}
		}
	}
	for n := -1; n <= 6; n++ {
		if x := seen[[2]int{n, 0}]; x[0] > 0 {
			t.Logf("%d untapped lands (-1: fewer than 2 Plains or no creature): held %d times, kicked cast offered %d", n, x[0], x[1])
		}
	}
}
