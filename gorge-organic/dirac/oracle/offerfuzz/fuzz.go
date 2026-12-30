package offerfuzz

import (
	"fmt"
	"math/rand/v2"
	"runtime/debug"
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
)

type counts struct {
	Groups, Refused, Boards, Decisions, Tried, Unfinished, Failures int
	why                                                             map[string]int
}

type run struct {
	n      counts
	fails  map[string]*Fail
	dealt  map[string]bool
	played map[string]bool
	// missing are listed cards no card mix held
	missing []string
}

func (r *run) add(f Fail) {
	r.n.Failures++
	k := f.Class + ": " + f.Sig
	if old := r.fails[k]; old != nil {
		old.Count++
		if len(f.Path) < len(old.Path) {
			f.Count = old.Count
			*old = f
		}
		return
	}
	f.Count = 1
	f.Detail, _, _ = strings.Cut(f.Detail, "\n") // a stack names local folders
	r.fails[k] = &f
	fmt.Printf("NEW %s\n", k)
}

const (
	maxAsks    = 60 // decisions a board is played for
	maxOptions = 48 // options tried at one decision
)

// lastPlay is the last cast, activation or land among the game's answers: what a
// question asked afterwards belongs to.
func lastPlay(path []Step) string {
	for i := len(path) - 1; i >= 0; i-- {
		if isPlay(dirac.ActionKind(path[i].Kind)) {
			return " after " + bareSig(path[i])
		}
	}
	return ""
}

// play plays one board, trying the options of every decision. stop, when set,
// ends the walk at the first failure it accepts.
func (r *run) play(t *table, b Board, rng *rand.Rand) {
	var g *game
	var path []Step
	defer func() {
		if x := recover(); x != nil { // the game's own line panicked, not a tried option
			sig, detail := panicFail(x, debug.Stack())
			r.add(Fail{Class: "panic", Sig: "game: " + sig, Detail: detail, Board: b, Path: path})
		}
	}()
	g, err := t.start(b)
	if err != nil {
		r.n.why["no start: "+digits.ReplaceAllString(err.Error(), "N")]++
		return
	}
	defer dirac.ReleaseTable(g.tb)
	r.n.Boards++
	for ask := 0; ask < maxAsks; ask++ {
		g.s.StepInto(g.d)
		if x := g.s.StallReason(); x != 0 {
			if dirac.StallIsUnmodelled(x) {
				after := " at the start"
				if len(path) > 0 {
					after = " after " + bareSig(path[len(path)-1])
				}
				r.add(Fail{Class: "stall", Sig: "game stops " + dirac.StallName(x) + after, Board: b, Path: path})
			}
			r.n.why["stalled: "+dirac.StallName(x)]++
			return
		}
		if g.d.Kind == dirac.DkNone {
			return
		}
		if g.d.N == 0 {
			r.add(Fail{Class: "panic", Sig: fmt.Sprintf("a question with no options, kind %d sub %d", g.d.Kind, g.d.Sub), Board: b, Path: path})
			return
		}
		r.n.Decisions++
		if c, sig, detail := g.reask(); c != "" {
			sig += lastPlay(path)
			r.add(Fail{Class: c, Sig: sig, Detail: detail, Board: b, Path: slices.Clone(path)})
		}
		if g.d.Kind == dirac.DkPriority {
			if why := g.broken(g.s); why != "" {
				r.add(Fail{Class: "broken", Sig: "broken: " + ruleSig(why) + lastPlay(path), Detail: why, Board: b, Path: slices.Clone(path)})
			}
		}
		if sig, detail := g.illegal(); sig != "" {
			r.add(Fail{Class: "illegal", Sig: sig + lastPlay(path), Detail: detail, Board: b, Path: slices.Clone(path)})
		}
		if card := g.missing(); card != "" {
			r.add(Fail{Class: "missing", Sig: "not offered: " + card, Board: b, Path: slices.Clone(path)})
		}
		opts := slices.Clone(g.d.Options[:g.d.N])
		if len(opts) > maxOptions {
			rng.Shuffle(len(opts), func(i, j int) { opts[i], opts[j] = opts[j], opts[i] })
			opts = opts[:maxOptions]
		}
		for _, a := range opts {
			// a play is tried several ways: its targets, modes and costs are
			// picked at random
			n := 1
			if g.d.Kind == dirac.DkPriority && isPlay(a.Kind()) {
				n = 4
				if a.Source() != 0 && dirac.IsObjTarget(a.Source()) {
					r.played[bare(g.name(g.s, a.Source()))] = true
				}
			}
			for range n {
				r.n.Tried++
				c, sig, detail, did, ok := g.try(a, random(rng))
				if !ok {
					r.n.Unfinished++
				}
				if c != "" {
					_, seen := r.fails[c+": "+sig]
					r.add(Fail{Class: c, Sig: sig, Detail: detail, Board: b, Path: slices.Clone(path), Try: did})
					if !seen {
						break
					}
				}
			}
		}
		a := choose(rng, g.d)
		path = append(path, g.step(g.s, a))
		g.note(a)
		g.s.Apply(a)
	}
}

func bare(s string) string {
	s, _, _ = strings.Cut(s, "#")
	return s
}

// Names reads a card list: one name a line, # starting a comment.
func Names(list string, into []string) []string {
	for _, l := range strings.Split(list, "\n") {
		l = strings.TrimSpace(l)
		if l != "" && !strings.HasPrefix(l, "#") && !slices.Contains(into, l) {
			into = append(into, l)
		}
	}
	return into
}

// fuzz deals groups card mixes of all and plays boards of each.
func fuzz(all, en []string, cardsDir string, seed uint64, groups, boards int) *run {
	en = slices.DeleteFunc(slices.Clone(en), func(n string) bool { return !slices.Contains(all, n) })
	all = slices.Clone(all)
	for _, n := range en {
		if !slices.Contains(all, n) {
			all = append(all, n)
		}
	}
	pl := &pools{all: all, enablers: en}
	cp := scan(cardsDir)
	for _, n := range all {
		front, _, _ := strings.Cut(n, " // ")
		if cp.land[front] {
			pl.lands = append(pl.lands, n)
		}
	}
	r := &run{fails: map[string]*Fail{}, dealt: map[string]bool{}, played: map[string]bool{}}
	r.n.why = map[string]int{}
	rng := rand.New(rand.NewPCG(seed, 77))
	walk := slices.Clone(all)
	rng.Shuffle(len(walk), func(i, j int) { walk[i], walk[j] = walk[j], walk[i] })
	at := 0
	for g := 0; g < groups; g++ {
		names := pl.group(rng, walk, &at)
		t, err := lower(names, cardsDir)
		r.n.Groups++
		if err != nil {
			r.n.Refused++
			r.n.why["group: "+digits.ReplaceAllString(err.Error(), "N")]++
			continue
		}
		for _, n := range t.names {
			r.dealt[n] = true
		}
		for i := 0; i < boards; i++ {
			brng := rand.New(rand.NewPCG(seed, uint64(g)<<32|uint64(i)))
			b, err := board(brng, t, brng.Uint64())
			if err != nil {
				continue
			}
			r.play(t, b, brng)
		}
	}
	for _, n := range all {
		if !r.dealt[n] {
			r.missing = append(r.missing, n)
		}
	}
	return r
}
