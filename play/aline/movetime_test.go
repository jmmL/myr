//go:build exp297

package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"math/rand/v2"
	"os"
	"path/filepath"
	"runtime/debug"
	"strconv"
	"strings"
	"testing"
	"time"

	"battlesphere/botlist"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/organic"
)

// TestMoveTime times the MH3 bot's moves in one game at a time, as a person waits for them, on crowded late boards: with
// the search's imagined games shared evenly between the threads (playout_fair_share 1, what Battlesphere plays with) and
// without (0). Both think about the same positions, right after each other, the first by the toss of a coin. The positions
// come from games between lobby decks that the bot plays without search. play/movetime.py reads the file.
//
//	MOVETIME  file to write, a line a position (goes on where a file stops)
//	POSITIONS how many (1200)     THREADS 8     TURN 10 (the first turn counted)     PERMANENTS 16 (on both sides together)
//	HOURS     stop after so long (2)
//
// The file's first line says with what it was made; a file made with something else is refused. A game in which the engine
// panics ends there, its position dropped for both, and leaves a line that says so.
func TestMoveTime(t *testing.T) {
	path := os.Getenv("MOVETIME")
	if path == "" {
		t.Skip("MOVETIME not set")
	}
	num := func(name string, or float64) float64 {
		if v := os.Getenv(name); v != "" {
			f, err := strconv.ParseFloat(v, 64)
			if err != nil {
				t.Fatal(err)
			}
			return f
		}
		return or
	}
	positions, threads, turn, crowded := int(num("POSITIONS", 1200)), int(num("THREADS", 8)), int(num("TURN", 10)), int(num("PERMANENTS", 16))
	stop := time.Now().Add(time.Duration(num("HOURS", 2) * float64(time.Hour)))
	var err error
	if root, err = filepath.Abs(data()); err != nil {
		t.Fatal(err)
	}
	_, specs, err := botlist.Read("../battlesphere.json")
	if err != nil {
		t.Fatal(err)
	}
	s := specs[1]
	organic.SetProf254(true) // how long each thread works, and waits for the slowest, in each round
	var arms [2]*organic.Arena
	for fair := range arms {
		ac, err := s.Config(root)
		if err != nil {
			t.Fatal(err)
		}
		ac.GoThreads, ac.FairShare, ac.Like = threads, fair, arms[0]
		net, err := organic.LoadGoNet(ac.GoNet)
		if err != nil {
			t.Fatal(err)
		}
		if arms[fair], err = organic.NewArena(ac, &goEval{n: net}); err != nil {
			t.Fatal(err)
		}
	}
	quick := noSearch(t, s, arms[0])
	set, err := cardset.ByName(s.Set)
	if err != nil {
		t.Fatal(err)
	}
	files, _ := filepath.Glob("../decks-aline/*MH3*.json")
	made := map[string]any{"engine": os.Getenv("ENGINE_COMMIT"), "arithmetic": os.Getenv("ORGANIC_GONET"), "threads": threads, "turn": turn, "permanents": crowded}
	done, first, old := goesOn(t, path, made)
	f, err := os.OpenFile(path, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	out := json.NewEncoder(f)
	if !old {
		if err := out.Encode(map[string]any{"made": made}); err != nil {
			t.Fatal(err)
		}
	}
	play := func(game uint64) {
		r := rand.New(rand.NewPCG(2703, game))
		lists := [][]cardset.Entry{}
		var names []string
		for range 2 {
			file := files[r.IntN(len(files))]
			raw, err := os.ReadFile(file)
			if err != nil {
				t.Fatal(err)
			}
			d, err := deck.Parse(raw)
			if err != nil {
				t.Fatal(err)
			}
			var es []cardset.Entry
			for _, c := range d.Cards {
				es = append(es, cardset.Entry{Name: c.Name, Count: c.Count})
			}
			lists, names = append(lists, es), append(names, strings.TrimSuffix(filepath.Base(file), ".json"))
		}
		defer func() {
			if p := recover(); p != nil {
				if err := out.Encode(map[string]any{"game": game, "decks": names, "panic": fmt.Sprint(p)}); err != nil {
					t.Fatal(err)
				}
				t.Logf("game %d, %v: the engine panicked: %v\n%s", game, names, p, debug.Stack())
			}
		}()
		tbl, ids, err := set.MatchupN(append(lists, arms[0].Belief()...))
		if err != nil {
			t.Fatal(err)
		}
		dirac.Register(tbl)
		defer dirac.ReleaseTable(tbl)
		cfg := dirac.PlayConfig()
		cfg.AutoTrample, cfg.Mulligans, cfg.OfferAll, cfg.KeepHand = true, 2, 3, 3
		var st dirac.State
		var d dirac.Decision
		var pj dirac.Projection
		st.InitN(tbl, [dirac.MaxSeats][]dirac.CardID{ids[0], ids[1]}, 2, r.Uint64(), cfg)
		var players [2]*organic.ArenaGame
		var think [2][2]*organic.ArenaGame // arm, seat
		for p := range players {
			if players[p], err = quick.NewGame(tbl, 0, game); err != nil {
				t.Fatal(err)
			}
		}
		taken, last := 0, -1
		for steps := 0; steps < 3000 && taken < 6 && done < positions; steps++ { // a few positions a game, a turn or more apart
			st.StepInto(&d)
			if d.Kind == dirac.DkNone || st.Turn() > 40 {
				break
			}
			organic.NoteSeen(&st, &d)
			p := d.Player
			if d.N > 1 && st.Turn() >= turn && st.Turn() > last && d.Kind != dirac.DkMulligan && r.IntN(3) == 0 {
				st.Project(&pj)
				n := 0
				for o := 0; o < int(pj.NObj); o++ {
					if pj.Objs[o].Zone == kop.ZoneBattlefield {
						n++
					}
				}
				if n >= crowded {
					rec := map[string]any{"game": game, "decks": names, "turn": st.Turn(), "kind": int(d.Kind), "options": int(d.N), "permanents": n}
					coin := r.IntN(2)
					for _, fair := range []int{coin, 1 - coin} {
						if think[fair][p] == nil {
							if think[fair][p], err = arms[fair].NewGame(tbl, s.Sims, game); err != nil {
								t.Fatal(err)
							}
							if !think[fair][p].Searched {
								t.Fatal("the seat does not search")
							}
						}
						b0, w0 := barrier()
						t0 := time.Now()
						a, err := think[fair][p].Pick(&st, &d)
						ms := float64(time.Since(t0).Microseconds()) / 1000
						if err != nil {
							t.Fatal(err)
						}
						b1, w1 := barrier()
						rec["fair"+strconv.Itoa(fair)] = map[string]any{"ms": ms, "busy_ms": float64(b1-b0) / 1e6, "wait_ms": float64(w1-w0) / 1e6, "pick": a}
					}
					rec["first"] = coin
					if err := out.Encode(rec); err != nil {
						t.Fatal(err)
					}
					done, taken, last = done+1, taken+1, st.Turn()
					if done%50 == 0 {
						t.Logf("%d positions", done)
						println("PROGRESS positions", done, "of", positions)
					}
				}
			}
			a, err := players[p].Pick(&st, &d)
			if err != nil {
				t.Fatal(err)
			}
			st.Apply(a)
		}
	}
	for game := first; done < positions && time.Now().Before(stop); game++ {
		play(game)
	}
	if done == 0 {
		t.Fatal("no positions")
	}
}

// goesOn is how many positions the file at path holds and the game to go on with, after cutting off a line that was not
// written to its end. It refuses a file made with anything else than made says.
func goesOn(t *testing.T, path string, made map[string]any) (done int, game uint64, old bool) {
	b, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		return 0, 1, false
	} else if err != nil {
		t.Fatal(err)
	}
	whole := b[:bytes.LastIndexByte(b, '\n')+1]
	if err := os.Truncate(path, int64(len(whole))); err != nil {
		t.Fatal(err)
	}
	game = 1
	for i, l := range bytes.Split(bytes.TrimSpace(whole), []byte("\n")) {
		if len(whole) == 0 {
			return 0, 1, false
		}
		var row struct {
			Made  json.RawMessage
			Game  uint64
			Panic string
		}
		if err := json.Unmarshal(l, &row); err != nil {
			t.Fatalf("%s line %d: %v", path, i+1, err)
		}
		if i == 0 {
			if want, _ := json.Marshal(made); string(want) != string(row.Made) {
				t.Fatalf("%s was made with %s, not with %s", path, row.Made, want)
			}
			continue
		}
		if game = row.Game + 1; row.Panic == "" {
			done++
		}
	}
	return done, game, true
}

// barrier is how long the search's threads have worked, and have waited for the slowest of a round, in ns.
func barrier() (busy, wait int64) {
	b := organic.Prof254Snapshot()["barriers"].(map[string]any)
	return b["busy_ns"].(int64), b["wait_ns"].(int64)
}
