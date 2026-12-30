package oracle

import (
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kgen"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/rules"
)

func revealManaSet(t *testing.T, pool string, names []string) cardset.Set {
	t.Helper()
	u := append([]string(nil), names...)
	slices.Sort(u)
	u = slices.Compact(u)
	cardsDir, err := cardset.CorpusDir()
	if err != nil {
		t.Fatal(err)
	}
	dir := t.TempDir()
	list := filepath.Join(dir, "cards.txt")
	if err := os.WriteFile(list, []byte(strings.Join(u, "\n")+"\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	out := filepath.Join(dir, "out")
	if err := os.Mkdir(out, 0o755); err != nil {
		t.Fatal(err)
	}
	if code := kgen.Main([]string{"-cards", cardsDir, "-card-list", list, "-pool", pool, "-out", out}); code != 0 {
		t.Fatalf("kgen %s: exit %d", pool, code)
	}
	pd, err := cardset.LoadFile(filepath.Join(out, pool+".ktab"))
	if err != nil {
		t.Fatal(err)
	}
	return cardset.Raw(cardset.NewDataSet(pd))
}

func buildRevealMatchup(t *testing.T, pool string, deck0, deck1 []cardset.Entry, start *rules.StartSpec) (cardset.Set, *kop.Table, *Matchup) {
	t.Helper()
	reg := synthReg(t)
	var cs [2][]*cards.Card
	var all []string
	for s, d := range [2][]cardset.Entry{deck0, deck1} {
		for _, e := range d {
			c, ok := reg.Lookup(e.Name)
			if !ok {
				t.Fatalf("%s not in corpus", e.Name)
			}
			for range e.Count {
				cs[s] = append(cs[s], c)
				all = append(all, e.Name)
			}
		}
	}
	set := revealManaSet(t, pool, all)
	tbl, _, _, err := set.Matchup(deck0, deck1)
	if err != nil {
		t.Fatal(err)
	}
	m, err := NewMatchup(reg, [2]string{pool + "-a", pool + "-b"}, cs, 0)
	if err != nil {
		t.Fatal(err)
	}
	m.Start = start
	return set, tbl, m
}

func revealCountPolicy(seed uint64, wantPicks int, didActivate, sawReveal *int) Policy {
	inner := castActivatePlayedPolicy(seed, map[string]int{})
	didHelix := 0
	return PolicyFunc(func(c *PickCtx) Canon {
		if c.G != nil {
			if d := c.G.E.Pending(); d != nil && d.Kind == decision.KChoose && d.ResumeKind == "reveal_pick" {
				if *sawReveal < wantPicks {
					for _, o := range c.D.Options {
						if o.Kind() != ActDone {
							*sawReveal++
							return o
						}
					}
				}
				for _, o := range c.D.Options {
					if o.Kind() == ActDone {
						return o
					}
				}
			}
			if d := c.G.E.Pending(); d != nil && d.Kind == decision.KChoose && len(d.Options) > 0 && d.Options[0].Kind == "x" {
				best := c.D.Options[0]
				for _, o := range c.D.Options {
					if o.Mode() > best.Mode() {
						best = o
					}
				}
				return best
			}
			if d := c.G.E.Pending(); d != nil && d.Kind == decision.KPriority {
				if *didActivate == 0 {
					for _, o := range c.D.Options {
						if o.Kind() == ActActivate {
							if goOpt, ok := c.G.GorgeOption(o); ok && strings.Contains(goOpt.Label, "for mana") {
								*didActivate++
								return o
							}
						}
					}
				}
				// Avoid livelocking on repeated X=0 Helix Pinnacle activations.
				if didHelix == 0 {
					for _, o := range c.D.Options {
						if o.Kind() == ActActivate {
							if goOpt, ok := c.G.GorgeOption(o); ok && strings.Contains(goOpt.Label, "tower counter") {
								didHelix++
								return o
							}
						}
					}
				}
				for _, o := range c.D.Options {
					if o.Kind() == ActActivate {
						if goOpt, ok := c.G.GorgeOption(o); ok && strings.Contains(goOpt.Label, "tower counter") {
							continue
						}
					}
					if o.Kind() == ActCast || o.Kind() == ActPlayLand {
						return o
					}
				}
				for _, o := range c.D.Options {
					if o.Kind() == ActPass {
						return o
					}
				}
			}
		}
		return inner.Pick(c)
	})
}

func cloneTable(tbl *kop.Table) *kop.Table {
	cp := *tbl
	cp.Cards = append([]kop.CardDef(nil), tbl.Cards...)
	for i := range cp.Cards {
		cp.Cards[i].Abilities = append([]kop.Ability(nil), tbl.Cards[i].Abilities...)
	}
	return &cp
}

func TestRevealManaLockstep(t *testing.T) {
	t.Parallel()
	filler := func(n int) []cardset.Entry {
		return []cardset.Entry{{Name: "Mountain", Count: n}, {Name: "Grizzly Bears", Count: 8}}
	}
	t.Run("Rosheen_Roaring_Prophet", func(t *testing.T) {
		deck0 := []cardset.Entry{
			{Name: "Rosheen, Roaring Prophet", Count: 1},
			{Name: "Helix Pinnacle", Count: 1},
			{Name: "Thran Forge", Count: 1},
			{Name: "Endless One", Count: 1},
			{Name: "Blaze", Count: 1},
			{Name: "Prophetic Prism", Count: 1},
			{Name: "Mountain", Count: 10},
			{Name: "Forest", Count: 10},
		}
		deck1 := filler(18)
		start := &rules.StartSpec{Seats: []rules.StartSeat{
			{Battlefield: []int{0, 1, 2}, Hand: []int{3, 4, 5}},
			{Battlefield: []int{0, 1}, Hand: []int{2, 3, 4}},
		}}
		set, tbl, m0 := buildRevealMatchup(t, "reveal-rosheen", deck0, deck1, start)
		for _, wantPicks := range []int{0, 1, 2} {
			for seed := uint64(1); seed <= 2; seed++ {
				m := *m0
				cfg := Config{GorgeAutopaySurface: seed%2 == 0, PriorityManaAsk: true}
				k, err := SetSide(set, tbl, cfg)(&m, seed)
				if err != nil {
					t.Fatal(err)
				}
				var didAct, sawRev int
				rc := RunConfig{Config: cfg, MaxDecisions: 200, MaxTurns: 4}
				res := Lockstep(&m, seed, k, revealCountPolicy(seed, wantPicks, &didAct, &sawRev), rc)
				CloseSide(k)
				if res.Div != nil {
					var acts []string
					for _, a := range res.Actions[:min(res.Div.At, len(res.Actions))] {
						acts = append(acts, a.String())
					}
					t.Fatalf("picks=%d seed=%d diverged at %d: %s %s %v %s | ref=%v | ker=%v | acts=%v",
						wantPicks, seed, res.Div.At, res.Div.What, res.Div.Field, res.Div.Diff, res.Div.Detail, res.Div.RefOptions, res.Div.KerOptions, acts)
				}
				if didAct == 0 {
					t.Fatalf("picks=%d seed=%d: never activated Rosheen for mana", wantPicks, seed)
				}
				if sawRev != wantPicks {
					t.Fatalf("picks=%d seed=%d: revealed %d cards, want %d", wantPicks, seed, sawRev, wantPicks)
				}
			}
		}
	})

	t.Run("Metalworker", func(t *testing.T) {
		deck0 := []cardset.Entry{
			{Name: "Metalworker", Count: 1},
			{Name: "Endless One", Count: 1},
			{Name: "Prophetic Prism", Count: 1},
			{Name: "Ornithopter", Count: 1},
			{Name: "Mountain", Count: 12},
		}
		deck1 := filler(18)
		start := &rules.StartSpec{Seats: []rules.StartSeat{
			{Battlefield: []int{0}, Hand: []int{1, 2, 3, 4}},
			{Battlefield: []int{0}, Hand: []int{1, 2}},
		}}
		set, tbl, m0 := buildRevealMatchup(t, "reveal-metalworker", deck0, deck1, start)
		for seed := uint64(1); seed <= 2; seed++ {
			m := *m0
			cfg := Config{GorgeAutopaySurface: seed%2 == 0, PriorityManaAsk: true}
			k, err := SetSide(set, tbl, cfg)(&m, seed)
			if err != nil {
				t.Fatal(err)
			}
			var didAct, sawRev int
			res := Lockstep(&m, seed, k, revealCountPolicy(seed, 2, &didAct, &sawRev), RunConfig{Config: cfg, MaxDecisions: 200, MaxTurns: 4})
			CloseSide(k)
			if res.Div != nil {
				var acts []string
				for _, a := range res.Actions[:min(res.Div.At, len(res.Actions))] {
					acts = append(acts, a.String())
				}
				t.Fatalf("seed=%d diverged at %d: %s %s %v %s | ref=%v | ker=%v | acts=%v",
					seed, res.Div.At, res.Div.What, res.Div.Field, res.Div.Diff, res.Div.Detail, res.Div.RefOptions, res.Div.KerOptions, acts)
			}
			if didAct == 0 || sawRev != 2 {
				t.Fatalf("seed=%d: activated=%d revealed=%d, want >=1 and 2", seed, didAct, sawRev)
			}
		}
	})

	t.Run("Sacellum_Godspeaker", func(t *testing.T) {
		deck0 := []cardset.Entry{
			{Name: "Sacellum Godspeaker", Count: 1},
			{Name: "Craw Wurm", Count: 1},
			{Name: "Grizzly Bears", Count: 1},
			{Name: "Forest", Count: 12},
		}
		deck1 := filler(18)
		start := &rules.StartSpec{Seats: []rules.StartSeat{
			{Battlefield: []int{0}, Hand: []int{1, 2, 3}},
			{Battlefield: []int{0}, Hand: []int{1, 2}},
		}}
		set, tbl, m0 := buildRevealMatchup(t, "reveal-godspeaker", deck0, deck1, start)
		for seed := uint64(1); seed <= 2; seed++ {
			m := *m0
			cfg := Config{GorgeAutopaySurface: seed%2 == 0, PriorityManaAsk: true}
			k, err := SetSide(set, tbl, cfg)(&m, seed)
			if err != nil {
				t.Fatal(err)
			}
			var didAct, sawRev int
			res := Lockstep(&m, seed, k, revealCountPolicy(seed, 1, &didAct, &sawRev), RunConfig{Config: cfg, MaxDecisions: 200, MaxTurns: 4})
			CloseSide(k)
			if res.Div != nil {
				var acts []string
				for _, a := range res.Actions[:min(res.Div.At, len(res.Actions))] {
					acts = append(acts, a.String())
				}
				t.Fatalf("seed=%d diverged at %d: %s %s %v %s | ref=%v | ker=%v | acts=%v",
					seed, res.Div.At, res.Div.What, res.Div.Field, res.Div.Diff, res.Div.Detail, res.Div.RefOptions, res.Div.KerOptions, acts)
			}
			if didAct == 0 || sawRev != 1 {
				t.Fatalf("seed=%d: activated=%d revealed=%d, want >=1 and 1", seed, didAct, sawRev)
			}
		}
	})

	t.Run("Rosheen_Meanderer_CostContainsX", func(t *testing.T) {
		deck0 := []cardset.Entry{
			{Name: "Rosheen Meanderer", Count: 1},
			{Name: "Helix Pinnacle", Count: 1},
			{Name: "Thran Forge", Count: 1},
			{Name: "Endless One", Count: 1},
			{Name: "Prophetic Prism", Count: 1},
			{Name: "Mountain", Count: 10},
			{Name: "Forest", Count: 10},
		}
		deck1 := filler(18)
		start := &rules.StartSpec{Seats: []rules.StartSeat{
			{Battlefield: []int{0, 1, 2}, Hand: []int{3, 4}},
			{Battlefield: []int{0, 1}, Hand: []int{2, 3}},
		}}
		set, tbl, m0 := buildRevealMatchup(t, "reveal-meanderer", deck0, deck1, start)
		for seed := uint64(1); seed <= 4; seed++ {
			m := *m0
			cfg := Config{GorgeAutopaySurface: seed%2 == 0}
			k, err := SetSide(set, tbl, cfg)(&m, seed)
			if err != nil {
				t.Fatal(err)
			}
			var didAct, sawRev int
			res := Lockstep(&m, seed, k, revealCountPolicy(seed, 0, &didAct, &sawRev), RunConfig{Config: cfg, MaxDecisions: 200, MaxTurns: 4})
			CloseSide(k)
			if res.Div != nil {
				var acts []string
				for _, a := range res.Actions[:min(res.Div.At, len(res.Actions))] {
					acts = append(acts, a.String())
				}
				t.Fatalf("seed=%d diverged at %d: %s %s %v %s | ref=%v | ker=%v | acts=%v",
					seed, res.Div.At, res.Div.What, res.Div.Field, res.Div.Diff, res.Div.Detail, res.Div.RefOptions, res.Div.KerOptions, acts)
			}
		}
	})
}

func TestRevealManaMutation(t *testing.T) {
	t.Parallel()
	deck0 := []cardset.Entry{
		{Name: "Rosheen, Roaring Prophet", Count: 1},
		{Name: "Helix Pinnacle", Count: 1},
		{Name: "Thran Forge", Count: 1},
		{Name: "Endless One", Count: 1},
		{Name: "Prophetic Prism", Count: 1},
		{Name: "Mountain", Count: 10},
	}
	deck1 := []cardset.Entry{{Name: "Mountain", Count: 18}, {Name: "Grizzly Bears", Count: 8}}
	start := &rules.StartSpec{Seats: []rules.StartSeat{
		{Battlefield: []int{0, 1, 2}, Hand: []int{3, 4}},
		{Battlefield: []int{0, 1}, Hand: []int{2, 3}},
	}}
	set, tbl, m0 := buildRevealMatchup(t, "reveal-mut", deck0, deck1, start)

	for _, tc := range []struct {
		name   string
		mutate func(def *kop.CardDef)
	}{
		{"drop_CostContainsX", func(def *kop.CardDef) {
			for i := range def.Abilities {
				if def.Abilities[i].ManaReveal {
					def.Abilities[i].ManaRestrict = 0
				}
			}
		}},
		{"wrong_multiplier", func(def *kop.CardDef) {
			for i := range def.Abilities {
				if def.Abilities[i].ManaReveal {
					def.Abilities[i].ManaN = 1
				}
			}
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			mt := cloneTable(tbl)
			found := false
			for i := range mt.Cards {
				if mt.Cards[i].Name == "Rosheen, Roaring Prophet" {
					tc.mutate(&mt.Cards[i])
					found = true
				}
			}
			if !found {
				t.Fatal("Rosheen, Roaring Prophet not found in table")
			}
			m := *m0
			cfg := Config{PriorityManaAsk: true}
			k, err := SetSide(set, mt, cfg)(&m, 1)
			if err != nil {
				t.Fatal(err)
			}
			var didAct, sawRev int
			res := Lockstep(&m, 1, k, revealCountPolicy(1, 1, &didAct, &sawRev), RunConfig{Config: cfg, MaxDecisions: 80, MaxTurns: 2})
			CloseSide(k)
			if res.Div == nil {
				t.Fatalf("mutation %s did not diverge", tc.name)
			}
		})
	}
}
