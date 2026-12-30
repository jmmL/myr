package organic

// The teacher (Battlesphere's after-game lesson): looks for a better line of play in a finished game, far harder than a bot looks during one.
//
// One question at a time: a position where a person had a choice, and the rest of that turn. A tree over that person's own moves is grown by
// playing the game out to its end, each time with what the person could not see dealt again (both libraries' order, the opponent's hand from the
// closed list), so a line is only as good as it is over everything the person had to reckon with. Below the tree the network plays both seats.
// The best line and the person's own are then compared on fresh deals (Compare): the tree's own numbers flatter the line it picked.

import (
	"cmp"
	"errors"
	"fmt"
	"math"
	"runtime/debug"
	"slices"
	"sync"
	"sync/atomic"
	"time"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/search"
)

// TeachMove names a move so that it can be found again in another deal of the same position: the same action on the same cards. A card in a hand or
// a library is known by what it is, everything else also by which one it is.
type TeachMove struct {
	Kind           dirac.ActionKind
	Mode           uint8
	Src, Tgt       dirac.CardID
	SrcObj, TgtObj int16
}

// NewTeachMove is a as played in s.
func NewTeachMove(s *dirac.State, a dirac.Action) TeachMove {
	m := TeachMove{Kind: a.Kind(), Mode: uint8(a.Mode()), Src: kop.NoCard, Tgt: kop.NoCard, SrcObj: -1, TgtObj: -1}
	name := func(c dirac.TCode) (dirac.CardID, int16) {
		if int(c) >= dirac.MaxObj {
			return kop.NoCard, int16(c)
		}
		o := dirac.Obj(c)
		if z := s.ObjZone(o); z == kop.ZoneHand || z == kop.ZoneLibrary {
			return s.ObjCard(o), -1
		}
		return s.ObjCard(o), int16(c)
	}
	switch a.Kind() {
	case dirac.AkPass, dirac.AkDone, dirac.AkMode, dirac.AkKeep, dirac.AkMulligan:
		return m
	case dirac.AkOrder:
		m.Src, m.SrcObj = name(a.Source())
		m.TgtObj = int16(a.Target())
		return m
	}
	m.Src, m.SrcObj = name(a.Source())
	switch a.Kind() {
	case dirac.AkTarget:
		m.Src, m.SrcObj = kop.NoCard, -1
		m.Tgt, m.TgtObj = name(a.Target())
	case dirac.AkBlock:
		m.Tgt, m.TgtObj = name(a.Target())
	default:
		m.TgtObj = int16(a.Target())
	}
	return m
}

// TeachChance reports a choice that is no part of a line, and that the network answers: one about cards that only this deal put there (a scry, a
// surveil, the top few cards), since a line has to make sense whatever they are, and how combat damage is divided, which a person is asked more
// often than the network.
func TeachChance(s *dirac.State, d *dirac.Decision) bool {
	if d.Kind != dirac.DkChoose {
		return false
	}
	switch d.Sub {
	case dirac.ChScry, dirac.ChSurveil, dirac.ChArrange, dirac.ChDrawUpto, dirac.ChDivide:
		return true
	case dirac.ChNone:
		n := 0
		for _, a := range d.Options[:d.N] {
			if o := a.Source(); a.Kind() == dirac.AkChoose && int(o) < dirac.MaxObj && s.ObjZone(dirac.Obj(o)) == kop.ZoneLibrary {
				n++
			}
		}
		return n > 0 && n <= 7
	}
	return false
}

// Find is m among d's options in s, or -1.
func (m TeachMove) Find(s *dirac.State, d *dirac.Decision) int {
	for i, a := range d.Options[:d.N] {
		if a.Kind() == m.Kind && NewTeachMove(s, a) == m {
			return i
		}
	}
	return -1
}

var teachPass = TeachMove{Kind: dirac.AkPass, Src: kop.NoCard, Tgt: kop.NoCard, SrcObj: -1, TgtObj: -1}

// TeachLine is a line being played: moves for one turn, as far as they can be found.
type TeachLine struct {
	Moves  []TeachMove
	Turn   int
	Played int  // how many were
	Broke  bool // the game went another way, or the turn ended, before the last one
	waits  int  // passes made while the line waited for the stack
}

// On says the line still has something to say in s.
func (l *TeachLine) On(s *dirac.State) bool {
	if !l.Broke && l.Played < len(l.Moves) && int(s.Turn()) != l.Turn {
		l.Broke = true
	}
	return !l.Broke && l.Played < len(l.Moves)
}

// Left is what is still to be played.
func (l *TeachLine) Left() []TeachMove {
	if l.Broke {
		return nil
	}
	return l.Moves[l.Played:]
}

// Pick is the line's answer to d, a question to its player in s: an option of d, or -1 where it has none. A move that is not on offer while
// something waits on the stack (the opponent answered) is waited for; any other ends the line.
func (l *TeachLine) Pick(s *dirac.State, d *dirac.Decision) int {
	if !l.On(s) || d.N < 2 || TeachChance(s, d) {
		return -1
	}
	if i := l.Moves[l.Played].Find(s, d); i >= 0 {
		l.Played++
		return i
	}
	if d.Kind == dirac.DkPriority && s.StackLen() > 0 && l.waits < 4 {
		if i := teachPass.Find(s, d); i >= 0 {
			l.waits++
			return i
		}
	}
	l.Broke = true
	return -1
}

// TeachPos is a position a person had to move in.
type TeachPos struct {
	S    dirac.State
	Seat uint8
	Turn int
}

// TeachConfig sets the work.
type TeachConfig struct {
	Workers int     // goroutines
	Rows    int     // games each has under way
	CPUCT   float64 // how much the tree tries moves it knows little about
	Even    float64 // the share of the network's move odds spread evenly, so that a move it dislikes is still tried
}

// Teacher plays games out from positions of one game.
type Teacher struct {
	a   *Arena
	g   *ArenaGame
	cfg TeachConfig
	wk  []*teachWorker
	// Asks counts network answers, Games the games played out.
	Asks, Games atomic.Int64
	// NetTime is the time spent in the network, summed over the workers, in nanoseconds; Batches its calls.
	NetTime, Batches atomic.Int64
	// Horizon: a game still going so many turns after its position is scored by the network (0: every game is played to its end). Not to be changed
	// while a run is under way.
	Horizon int
	stop    atomic.Bool
	broke   atomic.Pointer[error]
}

type teachWorker struct {
	dealer *search.Searcher
	rows   []*teachRow
	bs     GoBatchScratch
	src    rowsSrc
	ask    []int32
	want   []int32
	st     Stats
}

// teachRow is one game being played out.
type teachRow struct {
	sl    *slot
	row   int
	job   *teachJob
	rng   uint64
	path  []*teachKid
	node  *teachNode // the tree node the next own move belongs to (nil: outside the tree)
	next  int        // the next move of job.line, where it leads through a tree
	line  TeachLine  // job.line, where it is only played
	steps int
	value bool // the pending ask is for the score, not a move
}

// teachJob is one game to play out.
type teachJob struct {
	pos  *TeachPos
	deal int // which deal of the hidden cards
	seed uint64
	tree *TeachTree
	line []TeachMove
	lead bool       // line leads the way through tree, which learns from it
	plan *TeachTree // play the move this tree's games preferred, as long as it knows the position
	done func(v float64, l *TeachLine)
}

// TeachTree is what is known about one position's turn.
type TeachTree struct {
	Pos   *TeachPos
	leads [][]TeachMove
	mu    sync.Mutex
	root  teachNode
	n     int
}

type teachNode struct {
	kids []*teachKid
	n    int
}

type teachKid struct {
	move   TeachMove
	node   teachNode
	n      int     // games through it, those under way included
	fin    int     // finished
	w      float64 // their scores
	avail  int     // times it could have been chosen
	prior  float64 // sum of its odds over avail
	parent *teachNode
}

// NewTeacher starts a teacher on a's network and closed list, for the game whose table tbl is. a must have been made with GoNet, a closed list, and
// at least cfg.Workers x cfg.Rows PlayoutRows; it must not be used for anything else meanwhile.
func NewTeacher(a *Arena, tbl *kop.Table, cfg TeachConfig) (*Teacher, error) {
	if len(a.e.gonets) == 0 || a.e.gonets[0] == nil {
		return nil, errors.New("teacher: needs the Go network")
	}
	if cfg.Workers*cfg.Rows > len(a.bufs.NTok)-1 {
		return nil, errors.New("teacher: too few rows")
	}
	g, err := a.NewGame(tbl, 1, 1)
	if err != nil {
		return nil, err
	}
	if !g.Searched {
		return nil, errors.New("teacher: the game's table holds none of the closed list, so the opponent's hidden cards can't be dealt fairly")
	}
	t := &Teacher{a: a, g: g, cfg: cfg}
	for w := 0; w < cfg.Workers; w++ {
		opts := search.DefaultOptions()
		opts.Sims, opts.ClosedList, opts.UnbiasedDeal, opts.KeepSeen = 1, true, true, true
		pool := dirac.NewForkPool()
		k := &teachWorker{dealer: search.NewSearcher(opts, nil, nil), src: a.e.bufSrc()}
		k.dealer.UseForkPool(pool)
		k.dealer.Belief = g.sl.m.belief
		for r := 0; r < cfg.Rows; r++ {
			sub := &slot{e: a.e, optMap: make([]int, a.e.cfg.Options), world: true, m: g.sl.m, learner: -1, seatRep: -1}
			sub.s.UseForkPool(pool)
			k.rows = append(k.rows, &teachRow{sl: sub, row: 1 + w*cfg.Rows + r})
		}
		t.wk = append(t.wk, k)
	}
	return t, nil
}

// Stop ends the run under way at its next step.
func (t *Teacher) Stop() { t.stop.Store(true) }

// Stopped says Stop was called.
func (t *Teacher) Stopped() bool { return t.stop.Load() }

// Err is what broke a run and stopped the teacher, if anything did.
func (t *Teacher) Err() error {
	if e := t.broke.Load(); e != nil {
		return *e
	}
	return nil
}

// run plays the jobs next hands out until it returns nil.
func (t *Teacher) run(next func() *teachJob) {
	var wg sync.WaitGroup
	for _, w := range t.wk {
		wg.Add(1)
		go func() {
			defer wg.Done()
			defer func() { // a server's games must not end with a lesson that fails
				if p := recover(); p != nil {
					err := fmt.Errorf("teacher: %v\n%s", p, debug.Stack())
					t.broke.CompareAndSwap(nil, &err)
					t.Stop()
				}
			}()
			w.src = t.a.e.bufSrc()
			for {
				w.ask, w.want = w.ask[:0], w.want[:0]
				for _, r := range w.rows {
					for r.job == nil && !t.stop.Load() {
						if r.job = next(); r.job == nil {
							break
						}
						t.start(w, r)
						t.advance(w, r)
					}
					if r.job != nil {
						w.ask = append(w.ask, int32(r.row))
						k := int32(WantLogits)
						if r.value {
							k = WantValue
						}
						w.want = append(w.want, k)
					}
				}
				if len(w.ask) == 0 {
					return
				}
				if t.stop.Load() {
					for _, r := range w.rows {
						r.job = nil
					}
					return
				}
				began := time.Now()
				t.a.e.gonets[0].ForwardRows(&w.bs, &w.src, w.ask, w.want)
				t.NetTime.Add(int64(time.Since(began)))
				t.Batches.Add(1)
				t.Asks.Add(int64(len(w.ask)))
				for _, r := range w.rows {
					if r.job != nil {
						t.answer(w, r)
					}
				}
			}
		}()
	}
	wg.Wait()
}

func (t *Teacher) start(w *teachWorker, r *teachRow) {
	j := r.job
	s := &r.sl.s
	s.CopyFrom(&j.pos.S)
	// (Config.KeepBest stays: what a person could still cast depends on which lands the game tapped for them)
	s.ClearOpenDivide()
	s.SetAutoTrample()
	s.SetPlanFees(t.a.e.dcfg.PlanFees)
	s.SetNoElide(false)
	a, b := search.RedealSeed(j.seed, j.deal)
	w.dealer.DealWorld(s, j.pos.Seat, a, b)
	r.sl.worldRoot = int8(j.pos.Seat)
	r.rng = splitmix(j.seed ^ uint64(j.deal+1)*0xA24BAED4963EE407)
	r.path, r.node, r.next, r.steps, r.line = r.path[:0], nil, 0, 0, TeachLine{Turn: j.pos.Turn}
	if !j.lead {
		r.line.Moves = j.line
	}
	if j.tree != nil {
		r.node = &j.tree.root
	}
	if j.plan != nil {
		r.node = &j.plan.root
	}
}

func (t *Teacher) finish(r *teachRow, v float64) {
	t.Games.Add(1)
	if tr := r.job.tree; tr != nil {
		tr.mu.Lock()
		for _, k := range r.path {
			k.fin++
			k.w += v
		}
		tr.mu.Unlock()
	}
	if r.job.done != nil {
		r.job.done(v, &r.line)
	}
	r.job = nil
}

// advance runs r's game to its next question for the network, or to its end.
func (t *Teacher) advance(w *teachWorker, r *teachRow) {
	s, d, j := &r.sl.s, &r.sl.d, r.job
	for forced := 0; ; forced++ {
		s.StepInto(d)
		if d.Kind == dirac.DkNone || s.Over() {
			switch s.Winner() {
			case int8(j.pos.Seat):
				t.finish(r, 1)
			case -1:
				t.finish(r, 0.5)
			default:
				t.finish(r, 0)
			}
			return
		}
		if forced > 4000 || r.steps > 3000 {
			t.finish(r, 0.5)
			return
		}
		if d.Player == j.pos.Seat {
			if i := r.line.Pick(s, d); i >= 0 {
				r.steps++
				s.Apply(d.Options[i])
				continue
			}
		}
		if d.N == 1 {
			s.Apply(d.Options[0])
			continue
		}
		r.value = t.Horizon > 0 && int(s.Turn()) >= j.pos.Turn+t.Horizon
		if int(s.Turn()) != j.pos.Turn {
			r.node = nil
		}
		t.a.e.encodeAt(r.sl, s, d, r.row, &w.st)
		return
	}
}

// answer plays the network's answer, or the tree's choice, and goes on.
func (t *Teacher) answer(w *teachWorker, r *teachRow) {
	e, s, d, j := t.a.e, &r.sl.s, &r.sl.d, r.job
	if r.value {
		v := float64(e.sb.Value[r.row])
		if d.Player != j.pos.Seat {
			v = -v
		}
		t.finish(r, (v+1)/2)
		return
	}
	n := int(e.b.NOpt[r.row])
	lg := e.sb.Logits[r.row*e.cfg.Options:][:n]
	i := -1
	if d.Player == j.pos.Seat && r.node != nil && !TeachChance(s, d) {
		if j.plan != nil {
			i = t.planned(r, n)
		} else {
			i = t.descend(r, lg)
		}
	}
	if i < 0 {
		r.rng = splitmix(r.rng)
		i = sampleLogits(lg, float64(r.rng>>11)/(1<<53))
	}
	r.steps++
	s.Apply(d.Options[r.sl.optMap[i]])
	t.advance(w, r)
}

func softmax(lg []float32, p []float64) []float64 {
	m := slices.Max(lg)
	var z float64
	for _, x := range lg {
		q := math.Exp(float64(x - m))
		p = append(p, q)
		z += q
	}
	for i := range p {
		p[i] /= z
	}
	return p
}

func sampleLogits(lg []float32, u float64) int {
	var buf [128]float64
	for i, p := range softmax(lg, buf[:0]) {
		if u -= p; u < 0 {
			return i
		}
	}
	return len(lg) - 1
}

// descend chooses r's move at its tree node (an index of lg), or -1 where the tree ends.
func (t *Teacher) descend(r *teachRow, lg []float32) int {
	tr, s, d := r.job.tree, &r.sl.s, &r.sl.d
	var buf [128]float64
	p := softmax(lg, buf[:0])
	n := len(p)
	tr.mu.Lock()
	defer tr.mu.Unlock()
	nd := r.node
	nd.n++
	led := -1
	if j := r.job; j.lead && r.next < len(j.line) {
		if led = j.line[r.next].Find(s, d); led >= 0 {
			r.next++
		} else {
			r.next = len(j.line)
		}
	}
	if nd.n == 1 && nd != &tr.root && led < 0 { // a new node is played on by the network once before it grows
		r.node = nil
		return -1
	}
	var w, fin float64
	for _, k := range nd.kids {
		w += k.w
		fin += float64(k.fin)
	}
	base := (w + 0.5) / (fin + 1) // a move not tried yet starts at the node's own average, a little under it
	best, bi := math.Inf(-1), -1
	var bk *teachKid
	for i := 0; i < n; i++ {
		mv := NewTeachMove(s, d.Options[r.sl.optMap[i]])
		q := (1-t.cfg.Even)*p[i] + t.cfg.Even/float64(n)
		var k *teachKid
		for _, x := range nd.kids {
			if x.move == mv {
				k = x
				break
			}
		}
		if k == nil {
			k = &teachKid{move: mv, parent: nd}
			nd.kids = append(nd.kids, k)
		}
		k.avail++
		k.prior += q
		v := base - 0.05
		if k.n > 0 {
			v = (k.w + base) / float64(k.n+1) // games under way count as lost, which spreads the workers out
		}
		if u := v + t.cfg.CPUCT*q*math.Sqrt(float64(k.avail))/float64(1+k.n); led == r.sl.optMap[i] || led < 0 && u > best {
			best, bi, bk = u, i, k
		}
	}
	bk.n++
	r.path = append(r.path, bk)
	r.node = &bk.node
	return bi
}

// planned is the move at r's node that the tree's games preferred among those this deal offers (an index of the encoded options), or -1 where the
// tree knows too little.
func (t *Teacher) planned(r *teachRow, n int) int {
	var best *teachKid
	bi := -1
	for i := 0; i < n; i++ {
		mv := NewTeachMove(&r.sl.s, r.sl.d.Options[r.sl.optMap[i]])
		for _, k := range r.node.kids {
			if k.move == mv && k.fin >= teachLeast && (best == nil || k.fin > best.fin) {
				best, bi = k, i
			}
		}
	}
	if best == nil {
		r.node = nil
		return -1
	}
	r.node = &best.node
	return bi
}

// teachLeast is how many games must support a move before a plan plays it.
const teachLeast = 12

// NewTree starts on pos. Some of the games follow leads, lines worth improving on (what the person played, a line found from a later move), so that
// the tree looks for something better than those, and not only for something better than the network.
func (t *Teacher) NewTree(pos *TeachPos, leads ...[]TeachMove) *TeachTree {
	tr := &TeachTree{Pos: pos}
	for _, l := range leads {
		if len(l) > 0 && !slices.ContainsFunc(tr.leads, func(x []TeachMove) bool { return slices.Equal(x, l) }) {
			tr.leads = append(tr.leads, l)
		}
	}
	return tr
}

// Grow plays n more games into tr.
func (t *Teacher) Grow(tr *TeachTree, n int) {
	var left atomic.Int64
	left.Store(int64(n))
	t.run(func() *teachJob {
		if left.Add(-1) < 0 {
			return nil
		}
		tr.mu.Lock()
		k := tr.n
		tr.n++
		tr.mu.Unlock()
		j := &teachJob{pos: tr.Pos, tree: tr, deal: k, seed: 0x7465616368}
		if n := len(tr.leads); n > 0 && (k < 64 && k%2 == 0 || k%8 == 0) {
			j.line, j.lead = tr.leads[k/2%n], true
			if k >= 64 {
				j.line = tr.leads[k/8%n]
			}
		}
		return j
	})
}

// Best is tr's line: at each step the move played most, while at least least games support it. v is the tree's score of the line's last move.
func (tr *TeachTree) Best(least int) (line []TeachMove, v float64) {
	tr.mu.Lock()
	defer tr.mu.Unlock()
	nd := &tr.root
	for {
		var b *teachKid
		for _, k := range nd.kids {
			if b == nil || k.fin > b.fin {
				b = k
			}
		}
		if b == nil || b.fin < least {
			return line, v
		}
		line, v = append(line, b.move), b.w/float64(b.fin)
		nd = &b.node
	}
}

// Promising is up to n lines of tr that its games speak for most, by the low end of each one's range, none a part of another. The person's own line and
// the other leads were played more than they earned, so counting games (Best) would favour them.
func (tr *TeachTree) Promising(n, least int) [][]TeachMove {
	type cand struct {
		line []TeachMove
		low  float64
	}
	var cs []cand
	tr.mu.Lock()
	var walk func(nd *teachNode, line []TeachMove)
	walk = func(nd *teachNode, line []TeachMove) {
		for _, k := range nd.kids {
			if k.fin < least {
				continue
			}
			l := append(slices.Clip(line), k.move)
			f := float64(k.fin)
			p := (k.w + 1) / (f + 2)
			cs = append(cs, cand{l, p - math.Sqrt(p*(1-p)/f)})
			walk(&k.node, l)
		}
	}
	walk(&tr.root, nil)
	tr.mu.Unlock()
	slices.SortStableFunc(cs, func(a, b cand) int { return cmp.Compare(b.low, a.low) })
	var out [][]TeachMove
	for _, c := range cs {
		if len(out) == n {
			break
		}
		if !slices.ContainsFunc(out, func(x []TeachMove) bool { k := min(len(x), len(c.line)); return slices.Equal(x[:k], c.line[:k]) }) {
			out = append(out, c.line)
		}
	}
	return out
}

// Mean is the average score of all of tr's games.
func (tr *TeachTree) Mean() float64 {
	tr.mu.Lock()
	defer tr.mu.Unlock()
	var w, f float64
	for _, k := range tr.root.kids {
		w += k.w
		f += float64(k.fin)
	}
	return w / max(f, 1)
}

// Pick is the network's favourite move at d in s, for either player: what a lesson shows where its line has nothing to say.
func (t *Teacher) Pick(s *dirac.State, d *dirac.Decision) dirac.Action {
	if d.N == 1 {
		return d.Options[0]
	}
	// A trampler against a sole blocker: the network has never seen the
	// question, so take what every bot does (lethal, the rest over).
	if d.Kind == dirac.DkChoose && d.Sub == dirac.ChDivide {
		var to [dirac.MaxPerm]dirac.Obj
		if n, _ := s.FeatDivision(&to); n == 1 {
			return d.Options[0]
		}
		if _, ok := s.FeatDivisionShare(); ok { // nor this one
			return d.Options[0]
		}
	}
	w, r := t.wk[0], t.wk[0].rows[0]
	r.sl.s.CopyFrom(s)
	r.sl.s.ClearKeepBest()
	r.sl.s.ClearOpenDivide()
	r.sl.s.SetAutoTrample()
	r.sl.s.SetPlanFees(t.a.e.dcfg.PlanFees)
	r.sl.d = *d
	r.sl.worldRoot = int8(d.Player)
	t.a.e.encodeAt(r.sl, &r.sl.s, &r.sl.d, r.row, &w.st)
	w.src = t.a.e.bufSrc()
	w.ask, w.want = append(w.ask[:0], int32(r.row)), append(w.want[:0], WantLogits)
	t.a.e.gonets[0].ForwardRows(&w.bs, &w.src, w.ask, w.want)
	lg := t.a.e.sb.Logits[r.row*t.a.e.cfg.Options:][:t.a.e.b.NOpt[r.row]]
	return d.Options[r.sl.optMap[slices.Index(lg, slices.Max(lg))]]
}

// TeachScore is a line's result over a set of deals.
type TeachScore struct {
	Win      []float64 // by deal
	Followed []int     // by deal: moves of the line played before the deal went another way or the turn ended
}

// Compare plays each line over the same n deals (from seed), the network going on where a line ends.
func (t *Teacher) Compare(pos *TeachPos, lines [][]TeachMove, n int, seed uint64) []TeachScore {
	out := make([]TeachScore, len(lines))
	for i := range out {
		out[i] = TeachScore{Win: make([]float64, n), Followed: make([]int, n)}
	}
	var at atomic.Int64
	t.run(func() *teachJob {
		k := int(at.Add(1)) - 1
		if k >= n*len(lines) {
			return nil
		}
		l, deal := k%len(lines), k/len(lines)
		return &teachJob{pos: pos, line: lines[l], deal: deal, seed: seed, done: func(v float64, x *TeachLine) { out[l].Win[deal], out[l].Followed[deal] = v, x.Played }}
	})
	return out
}

// Try plays tr's own plan over the deals Compare would use for the same n and seed.
func (t *Teacher) Try(tr *TeachTree, n int, seed uint64) TeachScore {
	out := TeachScore{Win: make([]float64, n), Followed: make([]int, n)}
	var at atomic.Int64
	t.run(func() *teachJob {
		k := int(at.Add(1)) - 1
		if k >= n {
			return nil
		}
		return &teachJob{pos: tr.Pos, plan: tr, deal: k, seed: seed, done: func(v float64, _ *TeachLine) { out.Win[k] = v }}
	})
	return out
}

// Mean is the share won, and its standard error.
func (s TeachScore) Mean() (m, se float64) {
	for _, v := range s.Win {
		m += v
	}
	m /= float64(len(s.Win))
	for _, v := range s.Win {
		se += (v - m) * (v - m)
	}
	return m, math.Sqrt(se) / float64(len(s.Win))
}

// Began is the share of deals in which the line's first move was played.
func (s TeachScore) Began() float64 {
	n := 0
	for _, f := range s.Followed {
		if f > 0 {
			n++
		}
	}
	return float64(n) / float64(len(s.Followed))
}

// Gain is how much more a wins than b on the same deals, and its standard error.
func (a TeachScore) Gain(b TeachScore) (m, se float64) {
	d := TeachScore{Win: make([]float64, len(a.Win))}
	for i := range d.Win {
		d.Win[i] = a.Win[i] - b.Win[i]
	}
	return d.Mean()
}
