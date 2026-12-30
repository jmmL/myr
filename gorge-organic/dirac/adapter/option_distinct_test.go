package adapter

import (
	"bufio"
	"fmt"
	"os"
	"sort"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// optionRoute names how an option plays its object, apart from its label:
// the kind plus the mode word or alternative-cost index the arena draws a
// chip from.
func optionRoute(o decision.Option) string {
	r := o.Kind
	if o.Mode != "" {
		r += "/" + o.Mode
	}
	if o.AltCostIndex > 0 {
		r += fmt.Sprintf("/alt%d", o.AltCostIndex)
	}
	return r
}

// TestMH3OptionsTellApart plays random games over every MH3 card the arena's
// table plays and checks that, at every priority ask, no two options on the
// same object share a label: the arena's hand chips and menus show an option
// by its label, so two routes under one label (a modal DFC's land face named
// as its creature, Flare of Malice's sacrifice cast named as its plain cast)
// read as one, and the second looks never offered (arena, 21 Dec 2026). It
// writes each card's offered routes to $DIRAC_ROUTES_OUT when set. Skipped in short mode.
func TestMH3OptionsTellApart(t *testing.T) {
	if testing.Short() {
		t.Skip("plays every MH3 card (~2 min)")
	}
	reg := testutil.CorpusRegistry(t)
	e, err := New([]string{"fdnblbmh3"}, reg, dirac.SurfacePlay)
	if err != nil {
		t.Skip(err)
	}
	f, err := os.Open("../cardset/setlists/MH3.txt")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	var names []string
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		n := strings.TrimSpace(sc.Text())
		if n == "" || strings.HasPrefix(n, "#") {
			continue
		}
		c, ok := reg.Lookup(n)
		if !ok || len(c.Faces) == 0 || c.Faces[0] == nil {
			continue
		}
		if e.CheckDeck([]*cards.Card{c}) != nil {
			continue
		}
		names = append(names, n)
	}
	basics := []string{"Plains", "Island", "Swamp", "Mountain", "Forest"}
	routes := map[string]map[string]bool{}
	var clashes []string
	seenClash := map[string]bool{}
	const per, games = 6, 12
	var chunks [][]string
	for at := 0; at < len(names); at += per {
		chunk := names[at:min(at+per, len(names))]
		deck := map[string]int{}
		for _, n := range chunk {
			deck[n] = 4
		}
		for _, b := range basics {
			deck[b] += 4
		}
		d := labelDeck(t, reg, deck)
		if e.Accepts(game.Config{Seed: 1, Names: []string{"p0", "p1"}, Decks: [][]*cards.Card{d, d}}) != nil {
			// a pairing the table refuses: each card on its own
			for _, n := range chunk {
				chunks = append(chunks, []string{n})
			}
			continue
		}
		chunks = append(chunks, chunk)
	}
	for at, chunk := range chunks {
		deck := map[string]int{}
		for _, n := range chunk {
			deck[n] = 24 / len(chunk)
		}
		for _, b := range basics {
			deck[b] += 4
		}
		d := labelDeck(t, reg, deck)
		for i := 0; i < games; i++ {
			c := game.Config{Seed: uint64(21000 + at*games + i), Names: []string{"p0", "p1"}, Mulligans: 1, Decks: [][]*cards.Card{d, d}}
			if err := e.Accepts(c); err != nil {
				t.Logf("chunk %v: %v", chunk, err)
				break
			}
			gm, err := e.New(c)
			if err != nil {
				t.Fatal(err)
			}
			g := gm.(*Game)
			playOutRequired(t, g, c.Seed, func() {
				d := g.Pending()
				if d.Kind != decision.KPriority {
					return
				}
				byObj := map[uint64]map[string]string{}
				based := map[int]bool{}
				for _, pa := range d.PaymentActions {
					if pa.BaseOptionIndex != nil {
						based[*pa.BaseOptionIndex] = true
					}
					id := uint64(pa.Cast.Object)
					if byObj[id] == nil {
						byObj[id] = map[string]string{}
					}
					byObj[id][pa.Label] = "cast/pay"
					name := g.cardName(g.RefOf(pa.Cast.Object))
					if routes[name] == nil {
						routes[name] = map[string]bool{}
					}
					routes[name]["cast/pay"] = true
				}
				for _, o := range d.Options {
					if based[o.Index] {
						continue // the payment action's own base cast
					}
					if o.Obj == 0 {
						continue
					}
					name := g.cardName(g.RefOf(o.Obj))
					if routes[name] == nil {
						routes[name] = map[string]bool{}
					}
					routes[name][optionRoute(o)] = true
					id := uint64(o.Obj)
					if byObj[id] == nil {
						byObj[id] = map[string]string{}
					}
					k := o.Label
					if prev, ok := byObj[id][k]; ok && prev != optionRoute(o) {
						msg := fmt.Sprintf("%s: %q offered as %s and %s", name, o.Label, prev, optionRoute(o))
						if !seenClash[msg] {
							seenClash[msg] = true
							clashes = append(clashes, msg)
						}
					}
					byObj[id][k] = optionRoute(o)
				}
			})
		}
	}
	var lines []string
	for n, rs := range routes {
		var r []string
		for k := range rs {
			r = append(r, k)
		}
		sort.Strings(r)
		lines = append(lines, n+"\t"+strings.Join(r, " "))
	}
	sort.Strings(lines)
	if out := os.Getenv("DIRAC_ROUTES_OUT"); out != "" {
		if err := os.WriteFile(out, []byte(strings.Join(lines, "\n")+"\n"), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	t.Logf("%d MH3 cards played, %d objects with routes", len(names), len(lines))
	for _, c := range clashes {
		t.Error(c)
	}
}
