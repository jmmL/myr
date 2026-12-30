package organic

// A second engine for the search (the web app: Go's WebAssembly has one thread, so another core needs another copy of
// the program). The main engine sends the helper the position it is searching and, each round, half of the round's
// worlds; the helper plays those imagined games and sends their scores back. The main engine still adds up the scores
// and applies the stop rule itself.
//
// Which engine plays an imagined game never changes its score (playout.go, fill), so moves are those of one engine (but for asksBoth's limit). It
// is also tested as it goes: one game of every search is played on both, and a helper that disagrees is not used again;
// and after every search the helper checks itself (ServeHelper's healthy).
//
// While the main engine plays its half and decides whether to go on, the helper starts on its half of the next round.
// Those scores are used only if the search asks for them.
//
// The main engine never needs the helper: no answer in time, and it plays the missing games itself.

import (
	"encoding/binary"
	"fmt"
	"hash/fnv"
	"log"
	"math"
	"runtime"
	"sync"
	"time"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// Link is one end of the connection between the two engines. Messages arrive whole and in order.
type Link struct {
	send func([]byte)
	mu   sync.Mutex
	in   [][]byte
	wake chan struct{}
}

// NewLink is an end that sends with send, which must not keep its argument.
func NewLink(send func([]byte)) *Link { return &Link{send: send, wake: make(chan struct{}, 1)} }

// Receive hands over a message from the other end. It never blocks.
func (l *Link) Receive(b []byte) {
	l.mu.Lock()
	l.in = append(l.in, b)
	l.mu.Unlock()
	select {
	case l.wake <- struct{}{}:
	default:
	}
}

// Close tells this end that the other one is gone.
func (l *Link) Close() { l.Receive([]byte{msgGone}) }

func (l *Link) take() [][]byte {
	l.mu.Lock()
	defer l.mu.Unlock()
	in := l.in
	l.in = nil
	return in
}

// Message kinds. A job is a candidate and a world; a game is a card table both sides hold; a search has a number of its
// own, so that late scores of an earlier one are recognised.
const (
	msgHello   = 'H' // helper: ready; the build it runs
	msgGame    = 'G' // main: game id, table print, card names
	msgGameOK  = 'g' // helper: game id, 1 if it holds the same table
	msgSearch  = 'S' // main: the position and what a search's jobs share
	msgQueue   = 'Q' // main: the jobs wanted now, then those of the next round; replaces the last list
	msgStop    = 'X' // main: the search is over
	msgResults = 'R' // helper: scores
	msgGone    = 'Z' // the page, or a helper that no longer trusts itself: it is gone (Link.Close)
)

const (
	jobScored  = 1
	jobStopped = 2 // the engine stopped the imagined game (stops298.go)
)

type jobKey struct{ c, k uint16 }

type jobScore struct {
	how byte // 0: the move was not legal in that world
	v   float64
}

var le = binary.LittleEndian

// reader reads a message's fields; a short message sets bad and reads as zeros.
type reader struct {
	b   []byte
	bad bool
}

func (r *reader) next(n int) []byte {
	if len(r.b) < n {
		r.bad, r.b = true, nil
		return make([]byte, n)
	}
	x := r.b[:n]
	r.b = r.b[n:]
	return x
}
func (r *reader) u8() byte     { return r.next(1)[0] }
func (r *reader) u16() uint16  { return le.Uint16(r.next(2)) }
func (r *reader) u32() uint32  { return le.Uint32(r.next(4)) }
func (r *reader) u64() uint64  { return le.Uint64(r.next(8)) }
func (r *reader) f64() float64 { return math.Float64frombits(r.u64()) }

// tablePrint tells apart card tables: the names in order and the size of every list the rules index.
func tablePrint(t *kop.Table) uint64 {
	h := fnv.New64a()
	for i := range t.Cards {
		fmt.Fprintf(h, "%s|%s|%d\n", t.Cards[i].Name, t.CardName(kop.CardID(i)), len(t.Cards[i].Abilities))
	}
	fmt.Fprintln(h, t.Name, t.Subtypes, len(t.Filters), len(t.Exprs), len(t.Conds), len(t.Overrides), len(t.Emblems),
		len(t.FilterProgs), len(t.CostProgs), len(t.Sets), t.SVarNames, t.TypeVocab, t.NameCards, t.NameCardsAny)
	return h.Sum64()
}

// ---- the main engine's side ----

const (
	helperGrace = 2 * time.Second // most to wait for the helper beyond twice the main engine's own part of a round
	helperLates = 2               // so many missed waits in a row, and it is not used again
)

// Helper is the main engine's side of the link.
type Helper struct {
	l     *Link
	build string
	up    bool   // the helper said hello
	off   string // why it is not used any more
	lates int
	// Dropped, when set, is told once that the helper is not used any more, so that its memory can be freed.
	Dropped func(why string)

	tbl    *kop.Table // the table last announced
	game   uint32
	gameOK bool

	search uint32
	have   map[jobKey]jobScore // the running search's scores so far
	need   []int               // the round's jobs the helper is to play
	both   int                 // the job played on both engines this round (-1: none)
	share  time.Duration       // how long the main engine's part of the round took
	buf    []byte

	St HelperStats
}

// HelperStats counts what the helper did, for the speed test.
type HelperStats struct {
	Searches, Helped int64 // searches with the stop rule, and those the helper joined
	Jobs, Remote     int64 // imagined games used, and those the helper played
	Wait             time.Duration
	Lates            int64
}

// UseHelper gives a's searches a helper at the other end of l, which must run the same build. Call it before a plays.
func (a *Arena) UseHelper(l *Link, build string) *Helper {
	h := &Helper{l: l, build: build, have: map[jobKey]jobScore{}, both: -1}
	a.mu.Lock()
	a.e.help = h
	a.mu.Unlock()
	return h
}

// State is what the helper is doing, for the log: "" while it has not answered.
func (h *Helper) State() string {
	switch {
	case h.off != "":
		return "off: " + h.off
	case h.up:
		return "on"
	}
	return ""
}

func (h *Helper) drop(why string) {
	if h.off == "" {
		h.off = why
		h.tbl = nil
		log.Printf("second engine: not used any more: %s", why)
		if h.Dropped != nil {
			h.Dropped(why)
		}
	}
}

// drain reads what has arrived.
func (h *Helper) drain() {
	for _, m := range h.l.take() {
		r := &reader{b: m}
		switch r.u8() {
		case msgHello:
			if b := string(r.b); b != h.build {
				h.drop("it runs another version")
				continue
			}
			h.up = true
			log.Print("second engine: ready")
		case msgGameOK:
			if id, ok := r.u32(), r.u8() == 1; id == h.game {
				h.gameOK = ok
				if !ok {
					log.Print("second engine: it cannot hold this game's cards: one engine searches")
				}
			}
		case msgGone:
			h.up = false
			h.drop("it stopped")
		case msgResults:
			if r.u32() != h.search {
				continue
			}
			for len(r.b) > 0 && !r.bad {
				j := jobKey{r.u16(), r.u16()}
				if s := (jobScore{r.u8(), r.f64()}); !r.bad {
					h.have[j] = s
				}
			}
		}
	}
}

// announce has the helper build t, unless it is the table it already has or is building.
func (h *Helper) announce(t *kop.Table) {
	if h.tbl == t {
		return
	}
	h.tbl, h.gameOK = t, false
	h.game++
	b := le.AppendUint32([]byte{msgGame}, h.game)
	b = le.AppendUint64(b, tablePrint(t))
	for i := range t.Cards {
		n := t.Cards[i].Name
		b = append(le.AppendUint16(b, uint16(len(n))), n...)
	}
	h.l.send(b)
}

// helpBegin tells the helper about the search starting at sl. The search is helped only if it holds the game's table.
func (po *playout) helpBegin(sl *slot) {
	po.helped = false
	h := po.e.help
	po.jobsAll, po.jobsHere = 0, 0
	if h == nil {
		return
	}
	h.St.Searches++
	h.drain()
	plain := po.pnet == nil && po.jnet == nil && len(po.oppMix) == 0 && po.nested == 0 && !po.clair && po.slow == nil &&
		sl.m.deck[0] == nil && sl.m.deck[1] == nil && po.ev.model == 0
	if !h.up || h.off != "" || !plain {
		return
	}
	if h.announce(sl.m.tbl); !h.gameOK {
		return
	}
	h.search++
	clear(h.have)
	b := le.AppendUint32(append(h.buf[:0], msgSearch), h.search)
	b = le.AppendUint32(b, h.game)
	b = append(b, po.seat, sl.starter, sl.startPl)
	b = le.AppendUint64(b, po.ds)
	b = le.AppendUint32(b, uint32(po.stopTurn))
	b = le.AppendUint32(b, uint32(po.depth))
	b = le.AppendUint64(b, math.Float64bits(po.temp))
	b = le.AppendUint16(b, uint16(len(po.acts)))
	for _, a := range po.acts {
		b = le.AppendUint32(b, uint32(a))
	}
	h.buf = sl.s.AppendRaw(b)
	h.l.send(h.buf)
	h.St.Helped++
	po.helped, po.helpFresh, po.helpTold = true, true, true
}

// helpSplit divides the round in po.jobC / po.jobK (worlds m to m+n of the candidates in alive) between the engines:
// the helper has the later half of the worlds, and then the same half of the next round, which holds up to step worlds
// of K in all. po.order becomes the main engine's jobs.
func (po *playout) helpSplit(alive []int, m, n, K, step int) {
	po.order = nil
	po.jobsAll += len(po.jobC)
	if !po.helped {
		po.jobsHere += len(po.jobC)
		return
	}
	h := po.e.help
	from := m + (n+1)/2
	po.order = make([]int32, 0, len(po.jobC))
	h.need, h.both = h.need[:0], -1
	b := le.AppendUint32(append(h.buf[:0], msgQueue), h.search)
	at := len(b)
	b = le.AppendUint16(b, 0)
	for jb, k := range po.jobK {
		if int(k) < from {
			po.order = append(po.order, int32(jb))
			continue
		}
		h.need = append(h.need, jb)
		b = le.AppendUint16(le.AppendUint16(b, uint16(po.jobC[jb])), uint16(k))
	}
	le.PutUint16(b[at:], uint16(len(h.need)))
	if len(h.need) == 0 {
		po.jobsHere += len(po.order)
		return
	}
	if po.helpFresh {
		po.helpFresh = false
		h.both = h.need[0]
		po.order = append(po.order, int32(h.both))
	}
	po.jobsHere += len(po.order)
	m2 := m + n
	n2 := min(step, K-m2)
	for k := m2 + (n2+1)/2; k < m2+n2; k++ {
		for _, c := range alive {
			b = le.AppendUint16(le.AppendUint16(b, uint16(c)), uint16(k))
		}
	}
	h.buf = b
	h.l.send(b)
}

// helpCollect fills in the round's scores the helper has played, waiting for them, and plays the rest here.
func (po *playout) helpCollect(sl *slot, took time.Duration) {
	if !po.helped || po.order == nil || len(po.e.help.need) == 0 {
		return
	}
	h := po.e.help
	own := jobScore{}
	if h.both >= 0 {
		own = po.scoreOf(h.both)
	}
	h.St.Jobs += int64(len(po.jobC))
	key := func(jb int) jobKey { return jobKey{uint16(po.jobC[jb]), uint16(po.jobK[jb])} }
	missing := func() bool {
		for _, jb := range h.need {
			if _, ok := h.have[key(jb)]; !ok {
				return true
			}
		}
		return false
	}
	h.drain()
	if missing() {
		t0 := time.Now()
		most := 2*took + helperGrace
		if WebTimeLimit > 0 {
			most = min(most, WebTimeLimit)
		}
		late := time.NewTimer(most)
	wait:
		for missing() {
			select {
			case <-h.l.wake:
				if h.drain(); h.off != "" {
					po.helped = false
					break wait
				}
			case <-late.C:
				h.St.Lates++
				if h.lates++; h.lates >= helperLates {
					h.drop("it did not answer in time")
				}
				po.helped = false
				break wait
			}
		}
		late.Stop()
		h.St.Wait += time.Since(t0)
	}
	if po.helped {
		h.lates = 0
	}
	if h.both >= 0 {
		if s, ok := h.have[key(h.both)]; ok && s != own {
			h.drop(fmt.Sprintf("it scored an imagined game %v, this one %v", s, own))
			po.helped = false
			clear(h.have)
		}
	}
	po.order = po.order[:0]
	for _, jb := range h.need {
		s, ok := h.have[key(jb)]
		switch {
		case !ok && jb != h.both:
			po.order = append(po.order, int32(jb))
		case ok:
			po.val[jb], po.got[jb], po.stopped[jb] = s.v, s.how == jobScored, s.how == jobStopped
			h.St.Remote++
		}
	}
	if len(po.order) > 0 {
		po.next.Store(0)
		po.jobsHere += len(po.order)
		po.play(sl)
	}
}

// asksBoth is asks310 with the helper's share of the imagined games counted in, at what this engine's own games cost. The
// two engines' caches differ from one engine's, so a search that reaches the limit on asks can end a round earlier or
// later than it would on one engine.
func (po *playout) asksBoth() int64 {
	n := po.asks310()
	if po.jobsHere > 0 && po.jobsAll > po.jobsHere {
		n = n * int64(po.jobsAll) / int64(po.jobsHere)
	}
	return n
}

func (po *playout) scoreOf(jb int) jobScore {
	switch {
	case po.got[jb]:
		return jobScore{jobScored, po.val[jb]}
	case po.stopped[jb]:
		return jobScore{jobStopped, 0}
	}
	return jobScore{}
}

// helpEnd tells the helper to stop working ahead.
func (po *playout) helpEnd() {
	if h := po.e.help; po.helpTold && h.off == "" {
		h.l.send(le.AppendUint32([]byte{msgStop}, h.search))
	}
	po.helped, po.helpTold, po.order = false, false, nil
}

// ---- the helper's side ----

const pollEvery = 4 * time.Millisecond // how often a helper at work looks for messages

type helperServer struct {
	a       *Arena
	l       *Link
	yield   func()
	healthy func() bool

	msgs   [][]byte // read but not handled
	tbl    *kop.Table
	g      *ArenaGame
	game   uint32
	search uint32
	on     bool // a search is running
	want   []jobKey
	now    int // want[:now] is this round's
	done   map[jobKey]bool
	polled time.Time
	out    []byte
}

// ServeHelper makes a the helper at this end of l. It returns only if the arena cannot help at all. yield lets waiting
// messages arrive (a browser delivers them only while the program rests). healthy is asked after each search whether this
// engine's network still answers rightly; one that does not says goodbye.
func (a *Arena) ServeHelper(l *Link, build string, yield func(), healthy func() bool) error {
	if !a.partialOK && len(a.e.belief) == 0 || a.e.cfg.Playout == 0 || len(a.e.gonets) == 0 {
		return fmt.Errorf("organic: a helper needs play-out search answered in Go")
	}
	h := &helperServer{a: a, l: l, yield: yield, healthy: healthy, done: map[jobKey]bool{}}
	l.send(append([]byte{msgHello}, build...))
	for {
		h.msgs = append(h.msgs, l.take()...)
		for len(h.msgs) > 0 {
			m := h.msgs[0]
			h.msgs = h.msgs[1:]
			h.handle(m)
		}
		if !h.work() {
			<-l.wake
		}
	}
}

func (h *helperServer) handle(m []byte) {
	r := &reader{b: m}
	switch r.u8() {
	case msgGame:
		h.on = false
		h.game = r.u32()
		ok := byte(1)
		if err := h.newGame(r); err != nil {
			log.Printf("second engine: %v", err)
			h.g, ok = nil, 0
		}
		h.l.send(append(le.AppendUint32([]byte{msgGameOK}, h.game), ok))
	case msgSearch:
		h.on = false
		h.search = r.u32()
		if game := r.u32(); h.g == nil || game != h.game {
			return
		}
		if err := h.newSearch(r); err != nil {
			log.Printf("second engine: %v", err)
			h.l.send(append(le.AppendUint32([]byte{msgGameOK}, h.game), 0))
			return
		}
		h.on = true
	case msgQueue:
		h.queue(r)
	case msgStop:
		if r.u32() == h.search {
			h.on = false
			if !h.healthy() {
				h.l.send([]byte{msgGone})
			}
		}
	}
}

// newGame builds the main engine's card table here from its card names.
func (h *helperServer) newGame(r *reader) error {
	print := r.u64()
	var all []cardset.Entry
	set := h.a.e.set
	for len(r.b) > 0 && !r.bad {
		n := string(r.next(int(r.u16())))
		if _, ok := set.Lookup(n); ok { // the rest are tokens and faces, which come with their cards
			all = append(all, cardset.Entry{Name: n, Count: 1})
		}
	}
	tbl, _, err := set.MatchupN([][]cardset.Entry{all, nil})
	if err != nil {
		return err
	}
	if got := tablePrint(tbl); r.bad || got != print {
		return fmt.Errorf("another card table: %d cards, print %x, not %x", len(tbl.Cards), got, print)
	}
	// The last game goes first: its imagined games' rows are most of this engine's memory, which never shrinks again.
	if h.g = nil; h.tbl != nil {
		dirac.ReleaseTable(h.tbl)
	}
	clear(h.a.e.rowSlot)
	runtime.GC()
	h.tbl = tbl
	dirac.Register(tbl)
	g, err := h.a.NewGame(tbl, 1, 0)
	if err != nil {
		return err
	}
	if !g.Searched || g.z.po == nil {
		return fmt.Errorf("the closed list is not in the table")
	}
	h.g = g
	return nil
}

func (h *helperServer) newSearch(r *reader) error {
	po, sl := h.g.z.po, h.g.sl
	po.root, po.seat = sl, r.u8()
	sl.d.Player = po.seat
	sl.starter, sl.startPl = r.u8(), r.u8()
	po.ds = r.u64()
	po.stopTurn, po.depth = int(r.u32()), int(r.u32())
	po.temp = r.f64()
	po.C = int(r.u16())
	po.acts = po.acts[:0]
	for range po.C {
		po.acts = append(po.acts, dirac.Action(r.u32()))
	}
	if r.bad {
		return fmt.Errorf("a search message was cut short")
	}
	po.quiet = po.e.poQuiet(po.ev.model)
	var st Stats
	po.end142(&st) // the last search's cached answers
	for _, w := range po.workers {
		w.st = Stats{}
	}
	h.want, h.now = h.want[:0], 0
	clear(h.done)
	return sl.s.LoadRaw(h.tbl, r.b)
}

func (h *helperServer) queue(r *reader) {
	if r.u32() != h.search || !h.on {
		return
	}
	h.now = int(r.u16())
	h.want = h.want[:0]
	for len(r.b) > 0 {
		j := jobKey{r.u16(), r.u16()}
		if r.bad || int(j.c) >= h.g.z.po.C {
			h.want, h.now = nil, 0
			return
		}
		h.want = append(h.want, j)
	}
	h.now = min(h.now, len(h.want))
}

// work plays the jobs wanted now, or else those of the next round, and sends their scores. false: nothing to do.
func (h *helperServer) work() bool {
	if !h.on {
		return false
	}
	po := h.g.z.po
	pick := func(js []jobKey) {
		po.jobC, po.jobK = po.jobC[:0], po.jobK[:0]
		for _, j := range js {
			if !h.done[j] {
				po.jobC, po.jobK = append(po.jobC, int32(j.c)), append(po.jobK, int32(j.k))
			}
		}
	}
	if pick(h.want[:h.now]); len(po.jobC) == 0 {
		if pick(h.want[h.now:]); len(po.jobC) == 0 {
			return false
		}
	}
	po.roundReset()
	h.polled = time.Now()
	po.poll = h.poll
	po.play(po.root)
	po.poll = nil
	if h.on {
		h.report()
	}
	return true
}

// poll runs between the steps of the imagined games: true ends them, for the search they belong to is over.
func (h *helperServer) poll() bool {
	if !h.on {
		return true
	}
	if time.Since(h.polled) < pollEvery {
		return false
	}
	h.yield()
	h.polled = time.Now()
	for _, m := range h.l.take() {
		if h.on && len(h.msgs) == 0 && m[0] == msgQueue {
			h.queue(&reader{b: m}) // the running jobs go on; the new list is read after them
			continue
		}
		h.msgs = append(h.msgs, m)
		h.on = false
	}
	return !h.on
}

// report sends every score of the jobs just played.
func (h *helperServer) report() {
	po := h.g.z.po
	b := le.AppendUint32(append(h.out[:0], msgResults), h.search)
	for jb := range po.jobC {
		s := po.scoreOf(jb)
		j := jobKey{uint16(po.jobC[jb]), uint16(po.jobK[jb])}
		h.done[j] = true
		b = le.AppendUint64(append(le.AppendUint16(le.AppendUint16(b, j.c), j.k), s.how), math.Float64bits(s.v))
	}
	h.out = b
	h.l.send(b)
}
