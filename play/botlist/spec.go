// Package botlist is what a Battlesphere bot is: a network and the settings of its search, as one line of options or as an
// entry of play/battlesphere.json. Both versions of Battlesphere are built from it: play/aline (the server on the Mac) and
// play/webapp (the page that works offline).
package botlist

import (
	"fmt"
	"log"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"

	"github.com/adams-shaun/gorge/organic"
)

// Spec is one bot. Its file names are relative to a root folder.
type Spec struct {
	Name, Ckpt, Label  string
	Sims               int
	Playout            int     // play-out search: play-outs per candidate (exp 060; 0: tree search at sims)
	GoNet              string  // the checkpoint's .orgw export (needed for play-out search)
	StopZ, StopEq      float64 // exp 126 stop rule (cheap search; used for every crown candidate since 2026-12-13): 0 off
	StopStep           int
	Tau                float64 // play-out choice's prior weight (exp 158: 0.0067 crowned 2026-12-15); 0 = Battlesphere default 0.02
	OpenNet, BottomNet string  // learned opening / bottoming models (117 open_pNN.json, bottom_pNN.json; exp 134/192)
	// exp 245 (a8): exp 200's opening rules, 202's look-ahead imagined games, and speed switches that leave the moves
	// unchanged (142's play-out cache, 251's look cache, 252's batching)
	OpenRule, BottomRule string
	LookTau              float64
	LookK                int
	CacheMB, LookCacheMB int
	Batch, LookBatch     bool
	// exp 310, shorter waits on big boards: fast=1 keeps the two caches by hash and drops options already beaten (z 2).
	// Needs a Battlesphere engine with exp 310 (fast310.go; the launcher sets the build tag)
	Fast bool
	// asplayed=1: the MH3 bot's search as its matches play it (exps 298 and 311): hidden cards dealt evenly, seen cards
	// kept in place, a stopped imagined game counts for nothing. Needs the same engine as fast
	AsPlayed bool
	// bundle=1: exp 297's search improvements, which make a9 into a10 (bundle297.go; the launcher sets the build tag)
	Bundle bool
	// alloptions=1 and keephand=1: the engine's switches the network learned with, for the bot's own seat (c1: exps 249 and
	// 328). Not the search's settings but the table's, so they are given to aline.Register.
	AllOptions, KeepHand bool
	// format toggle (FDN / MH3): the model's card pool (set=fdnblbmh3; "" fdn), exp 227's player counters (plctr=1),
	// and the closed list the search deals imagined opponents from (pool=<pool.tsv>, belief=<train decks>)
	Set, Pool string
	PlCtr     bool
	Belief    int
}

// Parse reads a bot from the value of play/aline's -aline flag: name=checkpoint,option=value,...
func Parse(v string) (Spec, error) {
	parts := strings.Split(v, ",")
	name, ckpt, ok := strings.Cut(parts[0], "=")
	if !ok || name == "" || ckpt == "" {
		return Spec{}, fmt.Errorf("-aline %q: want name=checkpoint[,sims=N][,playout=N,gonet=PATH[,stopz=Z,stopeq=E,stopstep=S]][,label=...]", v)
	}
	s := Spec{Name: name, Ckpt: ckpt}
	for _, kv := range parts[1:] {
		k, val, _ := strings.Cut(kv, "=")
		switch k {
		case "sims":
			n, err := strconv.Atoi(val)
			if err != nil || n < 0 {
				return Spec{}, fmt.Errorf("-aline %s: sims %q", name, val)
			}
			s.Sims = n
		case "playout":
			n, err := strconv.Atoi(val)
			if err != nil || n < 0 {
				return Spec{}, fmt.Errorf("-aline %s: playout %q", name, val)
			}
			s.Playout = n
		case "gonet":
			s.GoNet = val
		case "stopz", "stopeq":
			f, err := strconv.ParseFloat(val, 64)
			if err != nil || f < 0 {
				return Spec{}, fmt.Errorf("-aline %s: %s %q", name, k, val)
			}
			if k == "stopz" {
				s.StopZ = f
			} else {
				s.StopEq = f
			}
		case "stopstep":
			n, err := strconv.Atoi(val)
			if err != nil || n < 0 {
				return Spec{}, fmt.Errorf("-aline %s: stopstep %q", name, val)
			}
			s.StopStep = n
		case "tau":
			f, err := strconv.ParseFloat(val, 64)
			if err != nil || f <= 0 {
				return Spec{}, fmt.Errorf("-aline %s: tau %q", name, val)
			}
			s.Tau = f
		case "openrule":
			s.OpenRule = val
		case "bottomrule":
			s.BottomRule = val
		case "looktau":
			f, err := strconv.ParseFloat(val, 64)
			if err != nil || f <= 0 {
				return Spec{}, fmt.Errorf("-aline %s: looktau %q", name, val)
			}
			s.LookTau = f
		case "lookk", "cachemb", "lookcachemb":
			n, err := strconv.Atoi(val)
			if err != nil || n < 0 {
				return Spec{}, fmt.Errorf("-aline %s: %s %q", name, k, val)
			}
			switch k {
			case "lookk":
				s.LookK = n
			case "cachemb":
				s.CacheMB = n
			default:
				s.LookCacheMB = n
			}
		case "set":
			s.Set = val
		case "pool":
			s.Pool = val
		case "plctr":
			on, err := strconv.ParseBool(val)
			if err != nil {
				return Spec{}, fmt.Errorf("-aline %s: plctr %q", name, val)
			}
			s.PlCtr = on
		case "belief":
			n, err := strconv.Atoi(val)
			if err != nil || n <= 0 {
				return Spec{}, fmt.Errorf("-aline %s: belief %q", name, val)
			}
			s.Belief = n
		case "batch", "lookbatch", "fast", "asplayed", "bundle", "alloptions", "keephand":
			on, err := strconv.ParseBool(val)
			if err != nil {
				return Spec{}, fmt.Errorf("-aline %s: %s %q", name, k, val)
			}
			switch k {
			case "batch":
				s.Batch = on
			case "lookbatch":
				s.LookBatch = on
			case "fast":
				s.Fast = on
			case "asplayed":
				s.AsPlayed = on
			case "bundle":
				s.Bundle = on
			case "alloptions":
				s.AllOptions = on
			case "keephand":
				s.KeepHand = on
			}
		case "clairvoyant", "playout_clairvoyant_models":
			return Spec{}, fmt.Errorf("-aline %s: %s sees the opponent's hidden cards; no Battlesphere bot may use it", name, k)
		case "opennet":
			s.OpenNet = val
		case "bottomnet":
			s.BottomNet = val
		case "label":
			s.Label = val
		default:
			return Spec{}, fmt.Errorf("-aline %s: unknown option %q", name, k)
		}
	}
	if (s.StopZ > 0 || s.StopEq > 0) && s.Playout == 0 {
		return Spec{}, fmt.Errorf("-aline %s: stopz/stopeq need playout", name)
	}
	if s.StopEq > 0 && s.StopZ == 0 {
		return Spec{}, fmt.Errorf("-aline %s: stopeq needs stopz > 0", name)
	}
	if s.BottomNet != "" && s.OpenNet == "" {
		return Spec{}, fmt.Errorf("-aline %s: bottomnet needs opennet", name)
	}
	if s.Playout > 0 && (s.GoNet == "" || s.Sims == 0) {
		return Spec{}, fmt.Errorf("-aline %s: playout needs gonet=PATH and sims > 0", name)
	}
	if (s.OpenRule != "" || s.BottomRule != "") && s.GoNet == "" {
		return Spec{}, fmt.Errorf("-aline %s: openrule/bottomrule need gonet=PATH", name)
	}
	if (s.OpenRule != "" || s.BottomRule != "") && (s.OpenNet != "" || s.BottomNet != "") {
		return Spec{}, fmt.Errorf("-aline %s: an opening rule and an opening net together", name)
	}
	if (s.LookTau > 0 || s.LookK > 0 || s.CacheMB > 0 || s.LookCacheMB > 0 || s.Batch || s.LookBatch) && s.Playout == 0 {
		return Spec{}, fmt.Errorf("-aline %s: looktau/lookk/cachemb/lookcachemb/batch/lookbatch need playout", name)
	}
	if s.Fast && (s.CacheMB == 0 || s.LookCacheMB == 0 || s.StopZ == 0) {
		return Spec{}, fmt.Errorf("-aline %s: fast needs cachemb, lookcachemb and stopz", name)
	}
	if s.AsPlayed && s.Playout == 0 {
		return Spec{}, fmt.Errorf("-aline %s: asplayed needs playout", name)
	}
	if s.Bundle && (s.LookTau == 0 || s.CacheMB == 0 || s.LookCacheMB == 0 || s.StopZ == 0) {
		return Spec{}, fmt.Errorf("-aline %s: bundle needs looktau, cachemb, lookcachemb and stopz", name)
	}
	return s, nil
}

// Config is the engine's settings for bot s, whose files are under root (after Defaults: card set, closed list and its size).
func (s Spec) Config(root string) (organic.ArenaConfig, error) {
	ac := organic.ArenaConfig{
		Deck:        anyDeck(root, s.Pool),
		Belief:      s.Belief,
		BeliefPool:  under(root, s.Pool),
		Set:         s.Set,
		CardsCompat: CardsCompat[s.Set],
		PlCtr:       s.PlCtr,
		// MH3's whole closed list cannot share one table (see closedList); its games search the part that fits
		PartialBelief: s.Set != "fdn",
		CardsDir:      filepath.Join(root, "gorge-organic/.cards"),
		Playout:       s.Playout,
		GoNet:         under(root, s.GoNet),
		GoThreads:     max(1, runtime.NumCPU()/2),
		StopZ:         s.StopZ,
		StopEq:        s.StopEq,
		StopStep:      s.StopStep,
		PlayoutTau:    s.Tau,
		OpenNet:       under(root, s.OpenNet),
		BottomNet:     under(root, s.BottomNet),
		// exp 245: a8
		OpenRule:     under(root, s.OpenRule),
		BottomRule:   under(root, s.BottomRule),
		LookTau:      s.LookTau,
		LookK:        s.LookK,
		CacheMB:      s.CacheMB,
		LookCacheMB:  s.LookCacheMB,
		PlayoutBatch: s.Batch,
		LookBatch:    s.LookBatch,
	}
	if s.Fast {
		if err := fast310(&ac); err != nil {
			return ac, fmt.Errorf("-aline %s: %w", s.Name, err)
		}
	}
	if s.AsPlayed {
		if err := asPlayed(&ac); err != nil {
			return ac, fmt.Errorf("-aline %s: %w", s.Name, err)
		}
	}
	if s.Bundle {
		if err := bundle297(&ac); err != nil {
			return ac, fmt.Errorf("-aline %s: %w", s.Name, err)
		}
	}
	return ac, nil
}

// CardsCompat is the smaller pools a set extends (organic/env.py's default for the Python side).
var CardsCompat = map[string]string{"fdnblb": "fdn", "fdnblbmh3": "fdn,fdnblb"}

// anyDeck is a deck of pool (the first row of its pool.tsv, which lists only decks the engine plays; FDN keeps the
// Battlesphere's old deck): Battlesphere Env needs one, its games bring their own.
func anyDeck(root, pool string) string {
	p := under(root, pool)
	dir := filepath.Join(filepath.Dir(p), "decks")
	if strings.HasSuffix(pool, "gorge/pool.tsv") {
		return filepath.Join(dir, "FDN_top_00004_RG.json")
	}
	b, err := os.ReadFile(p)
	if err != nil {
		log.Fatal(err)
	}
	lines := strings.SplitN(string(b), "\n", 3)
	if len(lines) < 2 || lines[1] == "" {
		log.Fatalf("no decks in %s", p)
	}
	name, _, _ := strings.Cut(lines[1], "\t")
	return filepath.Join(dir, name+".json")
}

// under is p under root when relative ("" stays "").
func under(root, p string) string {
	if p == "" || filepath.IsAbs(p) {
		return p
	}
	return filepath.Join(root, p)
}
