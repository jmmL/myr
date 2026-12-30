//go:build exp297

package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"testing"

	"battlesphere/botlist"
)

// data is the folder with the bots' files: DATA, or the repository (the Mac has them there).
func data() string {
	if d := os.Getenv("DATA"); d != "" {
		return d
	}
	return "../.."
}

func readJSON(t *testing.T, path string, v any) {
	t.Helper()
	b, err := os.ReadFile(path)
	if err == nil {
		err = json.Unmarshal(b, v)
	}
	if err != nil {
		t.Fatal(err)
	}
}

// TestC1AsCrowned: each bot of play/battlesphere.json plays with every setting and network or rule file that
// organic/bots/resolved gives that bot (organic/bots/current.json) on its card set, which is what the evaluator plays it with. A setting or file this
// test does not know fails it, so a new one cannot be left out here unseen. Not compared: imagined_opponents (the closed list,
// see matchOnly), and the play-outs' turns, depth and cap, which NewArena sets itself: those are written out below.
// TestParity then compares whole decisions.
func TestC1AsCrowned(t *testing.T) {
	type side struct {
		Files    map[string]struct{ Path, SHA256 string }
		Settings map[string]any
	}
	var c1 struct{ Sets map[string]side }
	var cur map[string]json.RawMessage
	readJSON(t, "../../organic/bots/current.json", &cur)
	var use struct {
		File         string
		Battlesphere struct{ File string }
	}
	if err := json.Unmarshal(cur["mh3"], &use); err != nil {
		t.Fatal(err)
	}
	if use.Battlesphere.File != "" { // Battlesphere plays another bot than the champion
		use.File = use.Battlesphere.File
	}
	readJSON(t, "../../organic/bots/resolved/"+filepath.Base(use.File), &c1)
	var list struct {
		Bots []struct {
			Name, Cut_from string
			SHA256         map[string]string
		}
	}
	readJSON(t, "../battlesphere.json", &list)
	_, bots, err := botlist.Read("../battlesphere.json")
	if err != nil {
		t.Fatal(err)
	}
	if len(bots) != 2 || len(c1.Sets) != 2 {
		t.Fatalf("%d bots, %d card sets", len(bots), len(c1.Sets))
	}
	// Settings of a match, not of the bot: when a run stops for crashes, and how many decks each closed list has (the
	// MH3 bot's own list is play/make_mh3_decks.py's).
	matchOnly := []string{"panic_stop_frac", "opp_belief"}
	for i, name := range []string{"fdn", "mh3"} {
		s, want := bots[i], c1.Sets[name]
		c, err := s.Config(data()) // DATA: the MH3 bot's list of decks is read for one deck
		if err != nil {
			t.Fatal(err)
		}
		got := map[string]any{
			"playout": c.Playout, "playout_tau": c.PlayoutTau, "playout_stop_z": c.StopZ, "playout_stop_eq": c.StopEq, "playout_stop_step": c.StopStep,
			"playout_turns": 2, "playout_depth": 40, "playout_cap": 16, // organic.NewArena's own, for every bot
			"playout_look_tau": c.LookTau, "playout_look_k": c.LookK, "look_ext": c.LookExt, "look_ext_combat_cap": c.LookExtCombatCap,
			"look_ext_rule": c.LookExtRule, "playout_drop_z": c.DropZ, "playout_max_asks": c.MaxAsks, "cache_key128": c.CacheKey128,
			"unbiased_deal": c.UnbiasedDeal, "seen_worlds": c.SeenWorlds, "stall_skip": c.StallSkip, "all_options": s.AllOptions, "keep_hand": s.KeepHand,
		}
		for k, v := range got {
			w, ok := want.Settings[k]
			if !ok {
				w = false // the evaluator leaves out what is off
			}
			if a, b := asJSON(v), asJSON(w); a != b {
				t.Errorf("%s: %s is %s, the bot on %s plays with %s", s.Name, k, a, name, b)
			}
		}
		for k := range want.Settings {
			if _, ok := got[k]; !ok && !slices.Contains(matchOnly, k) {
				t.Errorf("the bot on %s plays with %s, which this test does not compare", name, k)
			}
		}
		files := map[string]string{"gonet": "net", "openrule": "open_rule", "bottomrule": "bottom_rule"}
		if len(want.Files) != len(files) {
			t.Errorf("the bot on %s reads %d files, this test compares %d", name, len(want.Files), len(files))
		}
		for option, file := range files {
			from := i
			if option == "gonet" && list.Bots[i].Cut_from != "" { // cut from the whole network, which another bot plays
				for j, b := range list.Bots {
					if b.Name == list.Bots[i].Cut_from {
						from = j
					}
				}
			}
			if a, b := list.Bots[from].SHA256[option], want.Files[file].SHA256; a != b {
				t.Errorf("%s: %s is file %.12s, the bot on %s plays with %.12s", s.Name, option, a, name, b)
			}
		}
		for option, p := range map[string]string{"gonet": s.GoNet, "openrule": s.OpenRule, "bottomrule": s.BottomRule} {
			b, err := os.ReadFile(filepath.Join(data(), p))
			if err != nil {
				t.Fatal(err)
			}
			if h := sha256.Sum256(b); hex.EncodeToString(h[:]) != list.Bots[i].SHA256[option] {
				t.Errorf("%s: %s is not the file battlesphere.json names", s.Name, p)
			}
		}
	}
}

func asJSON(v any) string {
	b, err := json.Marshal(v)
	if err != nil {
		return fmt.Sprint(err)
	}
	return string(b)
}
