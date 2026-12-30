package organic

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"testing"
	"time"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
)

// TestArenaLookExt: 247's extended look and the other settings of a10 (exp 297's bundle) reach the arena seat's search,
// and are off unless asked for.
func TestArenaLookExt(t *testing.T) {
	look202Skip(t)
	rule := map[string]float64{"priority": 0.95, "modes": 0}
	base := ArenaConfig{Deck: sampleDecks(t, 1)[0], Belief: 400, BeliefPool: look202Pool, GoNet: look202Net, Playout: 8,
		StopZ: 2, StopEq: 0.005, StopStep: 8, LookTau: 0.03, LookK: 1, CacheMB: 4, LookCacheMB: 4}
	for _, on := range []bool{false, true} {
		c := base
		if on {
			c.LookExt, c.LookExtRule, c.LookExtCombatCap, c.DropZ, c.MaxAsks, c.UnbiasedDeal, c.CacheKey128 = true, rule, 4, 2, 10000, true, true
		}
		ar, err := NewArena(c, zeroEval{})
		if err != nil {
			t.Fatal(err)
		}
		d := ar.e.belief[0]
		lists := append([][]cardset.Entry{d, d}, ar.e.belief...)
		tbl, _, err := ar.e.set.MatchupN(lists)
		if err != nil {
			t.Fatal(err)
		}
		dirac.Register(tbl)
		g, err := ar.NewGame(tbl, 1, 7)
		if err != nil {
			t.Fatal(err)
		}
		po := g.z.po
		if ar.e.lookExt(0) != on || on && (ar.e.cfg.LookExtCombatCap != 4 || !reflect.DeepEqual(ar.e.cfg.LookExtRule, rule)) {
			t.Errorf("extended look %v, cap %d, rule %v, want %v", ar.e.lookExt(0), ar.e.cfg.LookExtCombatCap, ar.e.cfg.LookExtRule, on)
		}
		if (po.dropZ == 2) != on || (po.maxAsks == 10000) != on || po.workers[0].dealer.Opts.UnbiasedDeal != on {
			t.Errorf("drop %g, asks %d, fair dealing %v, want %v", po.dropZ, po.maxAsks, po.workers[0].dealer.Opts.UnbiasedDeal, on)
		}
	}
	for _, bad := range []func(*ArenaConfig){
		func(c *ArenaConfig) { c.LookExt, c.LookTau = true, 0 },
		func(c *ArenaConfig) { c.LookExtCombatCap = 4 },
		func(c *ArenaConfig) { c.LookExt, c.LookExtRule = true, map[string]float64{"combat": 1} },
	} {
		c := base
		bad(&c)
		if _, err := NewArena(c, zeroEval{}); err == nil {
			t.Errorf("accepted %+v", c)
		}
	}
}

// TestArenaReplay: an arena bot on recorded games picks what the bot picked there, with the match's own search seeds.
//
//	ARENA_REPLAY  folder of <pair>.jsonl (Config.MoveTrace) and <pair>.meta.json {"decks": [2 files], "deals": [[a, b, seed, seat], ...]}
//	ARENA_CFG     the bot's ArenaConfig as JSON
//	ARENA_SWITCHES 1: model 0's seat had all_options and keep_hand, model 1's had neither (c1's, exp 345)
//	ARENA_SEAT    model (default: model 0's moves are compared), opp (model 1's), both
//	ARENA_OUT     writes every pick and its time there, one JSON line a pick; with ARENA_ANY=1 a different move is no failure
//
// Run it with ORGANIC_GONET=cloop, as the games must be: other forwards round differently from one batch size to another.
func TestArenaReplay(t *testing.T) {
	dir, cf := os.Getenv("ARENA_REPLAY"), os.Getenv("ARENA_CFG")
	if dir == "" || cf == "" {
		t.Skip("ARENA_REPLAY or ARENA_CFG not set")
	}
	read := func(p string, v any) {
		b, err := os.ReadFile(p)
		if err == nil {
			err = json.Unmarshal(b, v)
		}
		if err != nil {
			t.Fatalf("%s: %v", p, err)
		}
	}
	var ac ArenaConfig
	read(cf, &ac)
	ar, err := NewArena(ac, zeroEval{})
	if err != nil {
		t.Fatal(err)
	}
	var out *json.Encoder
	if p := os.Getenv("ARENA_OUT"); p != "" {
		f, err := os.Create(p)
		if err != nil {
			t.Fatal(err)
		}
		defer f.Close()
		out = json.NewEncoder(f)
	}
	who := os.Getenv("ARENA_SEAT")
	metas, _ := filepath.Glob(filepath.Join(dir, "*.meta.json"))
	slices.Sort(metas)
	picks, differ, games := 0, 0, 0
	for _, mf := range metas {
		var meta struct {
			Decks []string
			Deals [][4]uint64
		}
		read(mf, &meta)
		c := ar.e.cfg // the games' Env: the bot's card set and closed list, the two decks
		e, err := New(Config{Set: c.Set, CardsCompat: c.CardsCompat, PlCtr: c.PlCtr, Decks: meta.Decks, Batch: 1, Tokens: c.Tokens,
			Options: c.Options, Mulligans: c.Mulligans, Workers: 1, CardsDir: c.CardsDir, OppBelief: c.OppBelief, OppBeliefPool: c.OppBeliefPool})
		if err != nil {
			t.Fatal(err)
		}
		m, err := e.getMatchup([2]int{0, 1})
		if err != nil {
			t.Fatal(err)
		}
		f, err := os.Open(mf[:len(mf)-len("meta.json")] + "jsonl")
		if err != nil {
			t.Fatal(err)
		}
		dec := json.NewDecoder(f)
	games:
		for dec.More() {
			var g struct {
				Deal, Seat int
				Moves      []dirac.Action
			}
			if err := dec.Decode(&g); err != nil {
				t.Fatal(err)
			}
			games++
			seed := meta.Deals[g.Deal][2]
			var s dirac.State
			var d dirac.Decision
			cfg := e.dcfg
			if os.Getenv("ARENA_SWITCHES") == "1" {
				cfg.OfferAll |= 1 << g.Seat
				cfg.KeepHand |= 1 << g.Seat
			}
			s.InitN(m.tbl, [dirac.MaxSeats][]dirac.CardID{m.ids[0], m.ids[1]}, 2, seed, cfg)
			var seats [2]*ArenaGame
			for p := range seats {
				if seats[p], err = ar.NewGame(m.tbl, 1, 0); err != nil {
					t.Fatal(err)
				}
				if !seats[p].Searched {
					t.Fatal("the seat doesn't search")
				}
				seats[p].sl.gameSeed = seed
				seats[p].z.newGame(seats[p].sl.m.belief, splitmix(seed^uint64(p+1)*0x9e3779b97f4a7c15)) // runSlot's
			}
			for k, want := range g.Moves {
				s.StepInto(&d)
				NoteSeen(&s, &d)
				if !slices.Contains(d.Options[:d.N], want) {
					t.Errorf("%s game %d move %d: the recorded move is not on offer; the rest of the game is left out", filepath.Base(mf), g.Deal, k)
					continue games
				}
				if mine := int(d.Player) == g.Seat; who == "both" || mine == (who != "opp") {
					t0 := time.Now()
					a, err := seats[d.Player].Pick(&s, &d)
					dt := time.Since(t0)
					if err != nil {
						t.Fatal(err)
					}
					if d.N > 1 {
						picks++
						if a != want {
							differ++
							if os.Getenv("ARENA_ANY") == "" {
								t.Errorf("%s game %d move %d (kind %d): picked %v, the match %v", filepath.Base(mf), g.Deal, k, d.Kind, a, want)
							}
						}
						if out != nil {
							out.Encode(map[string]any{"meta": filepath.Base(mf), "game": g.Deal, "move": k, "kind": d.Kind, "pick": a, "want": want, "ms": float64(dt.Microseconds()) / 1000})
						}
					}
				}
				s.Apply(want)
			}
			s.StepInto(&d)
			if d.Kind != dirac.DkNone {
				t.Errorf("%s game %d: not over after the recorded moves", mf, g.Deal)
			}
		}
		f.Close()
	}
	t.Logf("%d games, %d picks, %d different", games, picks, differ)
	if picks == 0 {
		t.Error("nothing compared")
	}
}
