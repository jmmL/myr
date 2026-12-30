package oracle

import (
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kgen"
	"github.com/adams-shaun/gorge/engine/events"
)

// TestCostlyMenu takes one play off the bot menu on small boards where only a costly source
// can pay for it, and the check must report it: Phyrexian Tower takes a creature, one that
// tapped for mana first, or the ability's own source; Lotus Petal is sacrificed. The last
// boards' plays do nothing or can't be paid, and are not reported.
func TestCostlyMenu(t *testing.T) {
	t.Parallel()
	dir := corpusDirOrSkip(t)
	c, err := OpenCorpus(dir, "")
	if err != nil {
		t.Fatal(err)
	}
	cases, err := LoadBridgeFile(filepath.Join("testdata", "botmenu-boards", "costly.json"), false)
	if err != nil {
		t.Fatal(err)
	}
	table := func(names []string) (cardset.Set, error) {
		d, err := kgen.SynthUnionTable(slices.Clone(names), dir, "botmenu-boards")
		if err != nil {
			return nil, err
		}
		return cardset.AllowUnverified(cardset.NewDataSet(d)), nil
	}
	const idle = "every source: a play that does nothing, its payment having sacrificed its targets or its own permanent"
	want := map[string]struct{ card, reported, skipped string }{
		"voidpouncer-kicked":                                     {"Voidpouncer|2|1", "Phyrexian Tower", ""},
		"arbiter-beside-the-tower":                               {"Arbiter of Woe|2|0", "Phyrexian Tower", ""},
		"hydra-bestowed-with-a-petal":                            {"Nyxborn Hydra|2|6", "sacrificed [Lotus Petal", ""},
		"kami-sacrificed-for-its-own-ability":                    {"Kami of Jealous Thirst|3|0", "sacrificed [Kami of Jealous Thirst", ""},
		"vault-on-the-creature-that-pays":                        {"Spymaster's Vault|3|1", "", idle},
		"stomp-paid-by-the-creature-that-deals-it":               {"Stump Stomp|2|0", "", idle},
		"vampire-that-would-adapt":                               {"Dreamdrinker Vampire|3|0", "", idle},
		"pteramander-priced-before-the-tower-takes-the-artifact": {"Etherium Pteramander|3|0", "sacrificed [Molten Gatekeeper", ""},
		"bolt-suspended-with-a-petal":                            {"Rift Bolt|2|15", "sacrificed [Lotus Petal", ""},
		"chalice-kicked-with-petals":                             {"Everflowing Chalice|2|1", "sacrificed [Lotus Petal", ""},
		"nullkite-emerged-from-the-towers-creature":              {"Herigast, Erupting Nullkite|2|15", "", ""},
		"arbiter-with-one-creature":                              {"Arbiter of Woe|2|0", "", ""},
	}
	if len(cases) != len(want) {
		t.Fatalf("%d boards, %d expectations", len(cases), len(want))
	}
	for i := range cases {
		bc := &cases[i]
		t.Run(bc.Name, func(t *testing.T) {
			t.Parallel()
			w := want[bc.Name]
			var st BotMenuStats
			var found *Divergence
			res := c.RunBridge(bc, table, BridgeConfig{Seed: 1, Arm: func(rc RunConfig, seed uint64) RunConfig {
				b := &botMenu{st: &st, rng2: seed}
				rc.Check = func(g *GorgeSide, k Side) *Divergence {
					if found != nil || g.fr == nil || g.fr.dk != DPriority {
						return nil
					}
					r := k.(*realSide)
					menu := r.fork(true).Step().Options
					u := g.probe()
					u.E.PoseUnpaid()
					u.unpaid = true
					for _, a := range u.Step().Options {
						if g.playName(a) != w.card && !slices.Contains(menu, a) {
							menu = append(menu, a) // only the board's play is missing
						}
					}
					menu = slices.DeleteFunc(menu, func(a Canon) bool { return g.playName(a) == w.card })
					found = b.costlyMenu(g, r, menu)
					return nil
				}
				return rc
			}})
			if res.Verdict != BridgeAgree {
				t.Fatalf("%+v", res)
			}
			switch {
			case w.reported == "" && found != nil:
				t.Errorf("reported: %s", found.Detail)
			case w.reported != "" && (found == nil || !strings.HasPrefix(found.Detail, w.card) || !strings.Contains(found.Detail, w.reported)):
				t.Errorf("%s, paid by %s, is reported as %+v", w.card, w.reported, found)
			}
			if st.CostlyTried == 0 || w.skipped != "" && st.Skipped[w.skipped] == 0 {
				t.Errorf("%d plays tried, skipped %v", st.CostlyTried, st.Skipped)
			}
		})
	}
}

// TestPaidInFull: gorge, asked for a play before it is paid, lets the same energy pay a mana ability and the play's own cost, and
// life be paid that can't change. Neither counts as a play the menu lacks.
func TestPaidInFull(t *testing.T) {
	t.Parallel()
	pay, _ := chooseCode("pay")
	life := []Canon{Pack(ActChoose+CanonKind(pay), RefNone, RefNone, 7)}
	spend := func(n int32) events.Event {
		return events.Event{Kind: events.PlayerCounterChange, Player: 1, Counter: "ENERGY", Amount: n}
	}
	lose := events.Event{Kind: events.LifeChange, Player: 1, Amount: -2}
	other := events.Event{Kind: events.LifeChange, Player: 0, Amount: -2}
	for _, c := range []struct {
		name    string
		es      []events.Event
		energy  int32
		answers []Canon
		want    bool
	}{
		{"nothing paid", nil, 0, nil, true},
		{"four of four energy", []events.Event{spend(-1), spend(-3)}, 4, nil, true},
		{"four of three energy", []events.Event{spend(-1), spend(-3)}, 3, nil, false},
		{"energy won in between", []events.Event{spend(-1), spend(1), spend(-3)}, 3, nil, true},
		{"life paid", []events.Event{lose}, 0, life, true},
		{"life that did not change", nil, 0, life, false},
		{"the other player's loss", []events.Event{other}, 0, life, false},
	} {
		if got := paidInFull(c.es, 1, c.energy, c.answers); got != c.want {
			t.Errorf("%s: %v, want %v", c.name, got, c.want)
		}
	}
}
