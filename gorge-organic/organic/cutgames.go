package organic

// Cut games: real games that ended without a winner, with their cause and a full replay record (Config.CutGames).
//
//	decisions  Config.MaxDecisions choices were made
//	panic      the engine panicked
//	rule       the engine met a card interaction that it doesn't play (Stats.RuleStops)
//	limit      one of the engine's fixed tables was full (Stats.CapStops)
//	draw       by the rules: an endless mandatory loop, or both players lost
//	refused    the matchup was never dealt (Stats.BadDeals)
//
// Stats.CutWhy counts every one of them. The file gets the first of each cause and reason, up to the limits below. A
// record holds both deck lists, the game's seed and settings and every move, so that it needs no network and no other
// file: ReplayCut plays it again on any engine. Nothing is read or written while a game goes on, and no game changes.

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"sync"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/lab"
)

const (
	maxCutRecords = 1000 // a file, for one Env; refused deals come on top
	maxCutSame    = 200  // of one cause and reason
	maxCutRefused = 3    // of one reason: they are known gaps, met again and again
	maxCutWhy     = 256  // reasons counted apart; the rest go under "other"
)

// CutGame is one line of Config.CutGames.
type CutGame struct {
	Cause        string          `json:"cause"`
	Why          string          `json:"why"`
	Meta         json.RawMessage `json:"meta,omitempty"` // Config.CutMeta: the engine's and the run's names, from the caller
	Swaps        uint64          `json:"net_swaps"`      // network changes in this Env before the game ended
	Set          string          `json:"set"`
	Decks        [2]lab.Deck     `json:"decks"`
	Belief       bool            `json:"belief,omitempty"` // the matchup's card table also held closed-list decks, which the replay leaves out
	Seed         uint64          `json:"seed"`
	HandSeed     uint64          `json:"hand_seed,omitempty"` // Deal.HandSeed: such a game can't be replayed from its record
	Config       dirac.Config    `json:"config"`
	MaxDecisions int             `json:"max_decisions"`
	Moves        []dirac.Action  `json:"moves"`
	End          CutEnd          `json:"end"`
}

// CutEnd is the position in which a game ended.
type CutEnd struct {
	Moves int    `json:"moves"`
	Turn  int    `json:"turn"`
	Life  [2]int `json:"life"`
}

func cutEnd(s *dirac.State, moves int) CutEnd {
	return CutEnd{moves, s.Turn(), [2]int{s.Life(0), s.Life(1)}}
}

type cutLog struct {
	mu    sync.Mutex
	n     int
	count map[string]int64
}

// cutCause is why a game that stands at s has no winner; over: the game itself is over.
func cutCause(s *dirac.State, over bool) (cause, why string) {
	switch {
	case !over:
		return "decisions", ""
	case s.Stalled() && s.StallReason() == dirac.StallLoop:
		return "draw", dirac.StallName(s.StallReason())
	case !gameStopped(s):
		return "draw", ""
	case dirac.StallIsUnmodelled(s.StallReason()):
		return "rule", dirac.StallName(s.StallReason())
	}
	return "limit", dirac.StallName(s.StallReason())
}

// noteCut counts sl's game and records it.
func (e *Env) noteCut(sl *slot, cause, why string) {
	if !e.cutKeep(cause, why, maxCutSame) {
		return
	}
	g := CutGame{Cause: cause, Why: why, Seed: sl.seed, Config: e.gameConfig(sl), MaxDecisions: e.cfg.MaxDecisions, Moves: sl.hist,
		End: cutEnd(&sl.s, len(sl.hist))}
	if sl.deal >= 0 && sl.deal < len(e.cfg.Deals) {
		g.HandSeed = e.cfg.Deals[sl.deal].HandSeed
	}
	e.writeCut(&g, sl.key)
}

// noteRefused counts a matchup that the engine refused and records its decks.
func (e *Env) noteRefused(key [2]int, why string) {
	if e.cutKeep("refused", why, maxCutRefused) {
		e.writeCut(&CutGame{Cause: "refused", Why: why, MaxDecisions: e.cfg.MaxDecisions, Config: e.dcfg}, key)
	}
}

// cutKeep counts one more cut game and reports whether it is to be recorded.
func (e *Env) cutKeep(cause, why string, same int64) bool {
	k := cause
	if why != "" {
		k += ": " + why
	}
	l := &e.cut
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.count[k] == 0 && len(l.count) >= maxCutWhy {
		k = cause + ": other"
	}
	if l.count == nil {
		l.count = map[string]int64{}
	}
	l.count[k]++
	if e.cfg.CutGames == "" || l.count[k] > same || cause != "refused" && l.n >= maxCutRecords {
		return false
	}
	if cause != "refused" {
		l.n++
	}
	return true
}

func (e *Env) writeCut(g *CutGame, key [2]int) {
	g.Meta, g.Swaps, g.Set, g.Belief = e.cfg.CutMeta, e.gen, e.cfg.Set, len(e.belief) > 0
	g.Decks = [2]lab.Deck{e.decks[key[0]], e.decks[key[1]]}
	raw, err := json.Marshal(g)
	if err == nil {
		e.cut.mu.Lock()
		defer e.cut.mu.Unlock()
		var f *os.File
		if f, err = os.OpenFile(e.cfg.CutGames, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644); err == nil {
			_, err = f.Write(append(raw, '\n')) // one write: two Envs may share the file
			err = errors.Join(err, f.Close())
		}
	}
	if err != nil { // never a reason to stop a run
		fmt.Fprintln(os.Stderr, "[organic] a cut game was not recorded:", err)
	}
}

// cutWhy is Stats.CutWhy.
func (e *Env) cutWhy() string {
	e.cut.mu.Lock()
	defer e.cut.mu.Unlock()
	if len(e.cut.count) == 0 {
		return ""
	}
	raw, _ := json.Marshal(e.cut.count)
	return string(raw)
}

// ReplayCut plays g's moves again with this program's engine and says how the game ended now: cause, reason and position.
// "ongoing" is a game that goes on after the last recorded move. err: the record can't be replayed here, or a recorded
// move is no longer offered.
func ReplayCut(g *CutGame) (cause, why string, end CutEnd, err error) {
	set, err := cardset.ByName(g.Set)
	if err != nil {
		return "", "", end, err
	}
	tbl, a, b, err := set.Matchup(g.Decks[0].Cards, g.Decks[1].Cards)
	if err != nil {
		return "refused", err.Error(), end, nil
	}
	if g.Cause == "refused" {
		return "ongoing", "", end, nil
	}
	if g.HandSeed != 0 {
		return "", "", end, errors.New("the game's first hand was set by Deal.HandSeed")
	}
	dirac.Register(tbl)
	defer dirac.ReleaseTable(tbl)
	var decks [dirac.MaxSeats][]kop.CardID
	decks[0], decks[1] = a, b
	s, n := new(dirac.State), 0
	defer func() {
		if r := recover(); r != nil {
			cause, why, end, err = "panic", fmt.Sprint(r), cutEnd(s, n), nil
		}
	}()
	s.InitN(tbl, decks, 2, g.Seed, g.Config)
	var d dirac.Decision
	for {
		s.StepInto(&d)
		if d.Kind == dirac.DkNone || n >= g.MaxDecisions || n == len(g.Moves) {
			break
		}
		ok := false
		for _, o := range d.Options[:d.N] {
			ok = ok || o == g.Moves[n]
		}
		if !ok {
			return "", "", cutEnd(s, n), fmt.Errorf("move %d is no longer offered", n+1)
		}
		n++ // before the move, as slot.hist: a panic counts it
		s.Apply(g.Moves[n-1])
	}
	end = cutEnd(s, n)
	over := d.Kind == dirac.DkNone
	switch {
	case over && s.Winner() >= 0:
		return "won", "", end, nil
	case !over && n < g.MaxDecisions:
		return "ongoing", "", end, nil
	}
	cause, why = cutCause(s, over)
	return cause, why, end, nil
}
