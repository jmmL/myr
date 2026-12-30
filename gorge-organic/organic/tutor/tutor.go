// Package tutor is a server's lessons: the turning points of its finished games (server/host LessonFinder), found by organic/aline's teacher.
package tutor

import (
	"errors"
	"fmt"
	"log"
	"maps"
	"math"
	"runtime"
	"slices"
	"sync"
	"sync/atomic"
	"time"

	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/engine/decision"

	"github.com/adams-shaun/gorge/organic"
	"github.com/adams-shaun/gorge/organic/aline"
	"github.com/adams-shaun/gorge/server/host"
	"github.com/adams-shaun/gorge/server/protocol"
)

// Tutor looks at one finished game at a time, on a few of the machine's cores.
type Tutor struct {
	arenas map[string]func() (*organic.Arena, error) // by bot policy
	// Idle is how long a search goes on with nobody asking after it: long enough for a page in the background, whose timers a browser slows.
	Idle time.Duration
	// Light is for a slow machine with one core: the first lesson found is shown while its better line is still being played out, and no position
	// says how often it is won from. The search also pauses when no turn as a whole holds a lesson: the choices within them wait for Harder.
	Light bool

	mu   sync.Mutex
	jobs map[string]*lessonJob
	won  map[string]*chances // by game
	busy chan struct{}
	rate map[string]float64 // network answers a second, by bot policy, once timed
}

type lessonJob struct {
	st    protocol.Lesson
	asked time.Time
	stop  bool
	// a search that has paused (state none, with more) goes on once harder is set; wake tells it to look at harder and stop
	harder bool
	wake   chan struct{}
	holds  bool // the search has its turn (Tutor.busy); only its own goroutine asks
	held   bool // from the pause until the clock runs again
}

func (j *lessonJob) paused() bool { return j.st.State == protocol.LessonNone && j.st.More }

// end stops j, for good.
func (j *lessonJob) end() {
	j.stop = true
	j.rouse()
}

func (j *lessonJob) rouse() {
	select {
	case j.wake <- struct{}{}:
	default:
	}
}

// tutorRows is how many imagined games each worker has under way.
const tutorRows = 16

// tutorKept is how many games' lessons are kept.
const tutorKept = 8

func tutorWorkers() int { return max(1, min(8, runtime.NumCPU()/2)) }

// TeachArena is a bot's settings made into the teacher's: the same network, closed list and card set, with room for the teacher's games.
func TeachArena(c organic.ArenaConfig) (*organic.Arena, error) {
	return organic.NewArena(organic.ArenaConfig{Deck: c.Deck, CardsDir: c.CardsDir, Set: c.Set, CardsCompat: c.CardsCompat, PlCtr: c.PlCtr, Belief: c.Belief,
		BeliefPool: c.BeliefPool, PartialBelief: c.PartialBelief, Like: c.Like, GoNet: c.GoNet, GoThreads: 1, Playout: 1, PlayoutRows: tutorWorkers() * tutorRows,
		UnbiasedDeal: true, SeenWorlds: true}, noModel{})
}

// noModel stands where an Arena wants its slower model: the teacher asks the Go network only.
type noModel struct{}

func (noModel) Eval(organic.Row, []float32) (float32, error) {
	return 0, errors.New("tutor: the teacher has only the Go network")
}

// New offers lessons on games against the bots of arenas, each made when it is first needed and dropped after the search.
func New(arenas map[string]func() (*organic.Arena, error)) *Tutor {
	return &Tutor{arenas: arenas, Idle: 2 * time.Minute, jobs: map[string]*lessonJob{}, won: map[string]*chances{}, rate: map[string]float64{}, busy: make(chan struct{}, 1)}
}

// Policies are the bots whose games can have a lesson.
func (t *Tutor) Policies() []string { return slices.Sorted(maps.Keys(t.arenas)) }

// Lesson is how far the search in game key is, begun by the first call. A search nobody asks after stops, and the next call begins it again, as
// it does one that failed.
func (t *Tutor) Lesson(key string, g host.FinishedGame) protocol.Lesson {
	t.mu.Lock()
	defer t.mu.Unlock()
	j := t.jobs[key]
	for _, c := range t.won {
		c.yield()
	}
	for _, o := range t.jobs {
		if o != j && o.paused() { // one search at a time holds its games in memory
			o.end()
		}
	}
	if j == nil || j.stop || j.st.State == protocol.LessonFailed {
		for k, o := range t.jobs {
			if o.stop || len(t.jobs) >= tutorKept && o.st.State != protocol.LessonLooking && !o.st.More {
				delete(t.jobs, k)
			}
		}
		j = &lessonJob{st: protocol.Lesson{State: protocol.LessonLooking}, wake: make(chan struct{}, 1)}
		t.jobs[key] = j
		go t.look(j, g)
	}
	j.asked = time.Now()
	return j.st
}

// Harder lets the search in game key go on, if it has paused.
func (t *Tutor) Harder(key string) {
	t.mu.Lock()
	defer t.mu.Unlock()
	for _, c := range t.won {
		c.yield()
	}
	if j := t.jobs[key]; j != nil && !j.stop && j.paused() {
		j.harder = true
		j.asked = time.Now()
		j.st = protocol.Lesson{State: protocol.LessonLooking}
		j.rouse()
	}
}

// pause says that j has found nothing so far, and waits to be told to go on (true) or to stop. Meanwhile others may work.
func (t *Tutor) pause(j *lessonJob) bool {
	<-t.busy
	j.holds = false
	t.mu.Lock()
	if !j.stop {
		j.st, j.held = protocol.Lesson{State: protocol.LessonNone, More: true}, true
	}
	for !j.stop && !j.harder {
		t.mu.Unlock()
		<-j.wake
		t.mu.Lock()
	}
	on := !j.stop
	t.mu.Unlock()
	if on { // one that has ended leaves at once, with all it holds in memory
		t.busy <- struct{}{}
		j.holds = true
	}
	return on
}

// Leave stops the work on game key, if it is still under way.
func (t *Tutor) Leave(key string) {
	t.mu.Lock()
	defer t.mu.Unlock()
	if j := t.jobs[key]; j != nil && (j.st.State == protocol.LessonLooking || j.st.More) {
		j.end()
	}
}

func (t *Tutor) look(j *lessonJob, g host.FinishedGame) {
	t.busy <- struct{}{}
	j.holds = true
	defer func() {
		if j.holds {
			<-t.busy
		}
	}()
	st, err := t.find(j, g)
	if err != nil {
		log.Printf("tutor: %v", err)
		st = protocol.Lesson{State: protocol.LessonFailed}
		t.mu.Lock()
		if j.st.Lesson != nil { // what is on show already stays
			st = j.st
			st.More = false
		}
		t.mu.Unlock()
	}
	t.mu.Lock()
	defer t.mu.Unlock()
	if !j.stop {
		j.st = st
	}
}

// idle marks j stopped, for good, once nobody has asked after it for a while.
func (t *Tutor) idle(j *lessonJob) bool {
	t.mu.Lock()
	defer t.mu.Unlock()
	if time.Since(j.asked) > t.Idle {
		j.end()
	}
	return j.stop
}

// search is a teacher on a finished game.
type search struct {
	*organic.Teacher
	fg      host.FinishedGame
	choices []*aline.TeachChoice
}

func start(fg host.FinishedGame) (*adapter.Game, error) {
	g, err := fg.Engine.New(fg.Config)
	if err != nil {
		return nil, err
	}
	a, ok := g.(*adapter.Game)
	if !ok {
		return nil, errors.New("only a dirac game has lessons")
	}
	return a, nil
}

func (t *Tutor) choices(fg host.FinishedGame) (*adapter.Game, []*aline.TeachChoice, error) {
	g, err := start(fg)
	if err != nil {
		return nil, nil, err
	}
	cs, err := aline.TeachChoices(g, fg.Intents, uint8(fg.Seat))
	return g, cs, err
}

func (t *Tutor) search(fg host.FinishedGame) (*search, error) {
	g, choices, err := t.choices(fg)
	if err != nil {
		return nil, err
	}
	if fg.Turn > 0 {
		choices = aline.InTurn(choices, fg.Turn)
	}
	arena, err := t.arenas[fg.Policy]()
	if err != nil {
		return nil, err
	}
	tc, err := organic.NewTeacher(arena, g.Table(), organic.TeachConfig{Workers: tutorWorkers(), Rows: tutorRows, CPUCT: 0.6, Even: 0.25})
	if err != nil {
		return nil, err
	}
	return &search{tc, fg, choices}, nil
}

// Ready says how long a search in g takes on this machine, by the speed of the last one here or else of a few short games from the middle of g.
// It says nothing while a search is under way.
func (t *Tutor) Ready(g host.FinishedGame) (out protocol.Lesson) {
	out.State = protocol.LessonReady
	select {
	case t.busy <- struct{}{}:
	default:
		return out
	}
	defer func() { <-t.busy }()
	defer func() {
		if r := recover(); r != nil {
			log.Printf("tutor: ready: panic: %v", r)
		}
	}()
	t.mu.Lock()
	rate := t.rate[g.Policy]
	t.mu.Unlock()
	var cs []*aline.TeachChoice
	var err error
	if rate > 0 {
		_, cs, err = t.choices(g)
	} else {
		cs, rate, err = t.time(g)
	}
	if err != nil || len(cs) == 0 || !(rate > 0) {
		log.Printf("tutor: ready: %d choices, %.0f answers a second, %v", len(cs), rate, err)
		return out
	}
	least, most := t.work(func() bool { return true }).Range(cs)
	if !t.Light { // the win chances of the shown positions: a lesson from the game's end, or one from its middle
		least += int64(len(g.Intents)/40) * 2 * stepAsks
		most += int64(len(g.Intents)/20) * 2 * stepAsks
	}
	out.Least, out.Most = int(math.Ceil(float64(least)/rate)), int(math.Ceil(float64(most)/rate))
	log.Printf("tutor: %.0f answers a second: a search takes %d to %d s", rate, out.Least, out.Most)
	return out
}

// work is how hard to look; pause is asked before the longer part of a search on a slow machine.
func (t *Tutor) work(pause func() bool) aline.TeachWork {
	w := aline.DefaultTeachWork
	if t.Light {
		w.Pause = pause
	} else {
		w.Keep = w.Top
	}
	return w
}

// stepAsks is about how many network answers the win chance of one shown position takes.
const stepAsks = 32000

// time finds out this machine's speed, in network answers a second.
func (t *Tutor) time(g host.FinishedGame) ([]*aline.TeachChoice, float64, error) {
	s, err := t.search(g)
	if err != nil || len(s.choices) == 0 {
		return nil, 0, err
	}
	defer runtime.KeepAlive(s.choices)
	s.Horizon = 2
	at := &s.choices[len(s.choices)/2].Pos
	s.Compare(at, [][]organic.TeachMove{nil}, tutorRows, 1) // the first ones also set things up
	from, began := s.Asks.Load(), time.Now()
	s.Compare(at, [][]organic.TeachMove{nil}, 6*tutorRows*tutorWorkers(), 2)
	// a search is up to a third slower than these games, whose asks go to the network in full batches
	rate := float64(s.Asks.Load()-from) / time.Since(began).Seconds() / 1.3
	if err := s.Err(); err != nil {
		return nil, 0, err
	}
	t.sped(g.Policy, rate)
	return s.choices, rate, nil
}

func (t *Tutor) sped(policy string, rate float64) {
	t.mu.Lock()
	t.rate[policy] = rate
	t.mu.Unlock()
}

func (t *Tutor) find(j *lessonJob, fg host.FinishedGame) (out protocol.Lesson, err error) {
	defer func() {
		if r := recover(); r != nil {
			err = fmt.Errorf("panic: %v", r)
		}
	}()
	if t.idle(j) {
		return out, nil
	}
	tc, err := t.search(fg)
	if err != nil {
		return out, err
	}
	began, base := time.Now(), int64(0) // the search, or since its pause; under t.mu
	var at, togo atomic.Int64           // what FindLessons last said, and how many answers it had by then
	progress := func() {
		n := tc.Asks.Load()
		left := max(togo.Load()-(n-at.Load()), togo.Load()/20)
		t.mu.Lock()
		defer t.mu.Unlock()
		n -= base
		if j.st.State != protocol.LessonLooking || j.held || n < 2000 { // before that its speed is a guess
			return
		}
		j.st.Done = max(j.st.Done, float64(n)/float64(n+left))
		j.st.Most = int(math.Ceil(time.Since(began).Seconds() * float64(left) / float64(n)))
	}
	done := make(chan struct{})
	defer close(done)
	go func() {
		tick := time.NewTicker(time.Second)
		defer tick.Stop()
		for {
			select {
			case <-done:
				return
			case <-tick.C:
				if t.idle(j) {
					tc.Stop()
					return
				}
				progress()
			}
		}
	}()
	parts := newStages(tc.Teacher)
	speed := func() { // t.mu not held
		if n := tc.Asks.Load() - base; !tc.Stopped() && n > 20000 {
			t.sped(fg.Policy, float64(n)/time.Since(began).Seconds())
		}
	}
	work := t.work(func() bool {
		speed()
		parts.begin("")
		log.Printf("tutor: nothing in the turns as wholes, %.1f s: %s", time.Since(began).Seconds(), parts)
		on := t.pause(j)
		t.mu.Lock()
		began, base, j.held = time.Now(), tc.Asks.Load(), false
		t.mu.Unlock()
		return on
	})
	work.Stage = parts.begin
	if fg.Turn > 0 { // little enough to look at all of it
		work.Pause, work.Passes = nil, true
		work.Top = min(work.Top, max(1, len(tc.choices)))
	}
	shows := int64(0) // the win chances of the shown positions are still to come
	if !t.Light {
		shows = int64(len(fg.Intents)/20) * 2 * stepAsks
	}
	lessons := aline.FindLessons(tc.Teacher, tc.choices, work, func(n int64) {
		at.Store(tc.Asks.Load())
		togo.Store(n + shows)
	})
	if err := tc.Err(); err != nil {
		return out, err
	}
	speed()
	parts.begin("")
	log.Printf("tutor: %d lessons in %.1f s, %d games in all, %d answers; in all: %s", len(lessons), time.Since(began).Seconds(), tc.Games.Load(), tc.Asks.Load()-base, parts)
	// the clearest lesson whose line also wins with the game's own cards, or else the clearest
	play := func(l *aline.Lesson, games int, each func(*protocol.LessonLines)) (*protocol.LessonLines, error) {
		g, err := start(fg)
		if err != nil {
			return nil, err
		}
		p, err := playLesson(tc.Teacher, g, fg, l, games, each)
		if tc.Err() != nil {
			return nil, tc.Err()
		}
		return p, err
	}
	var show *aline.Lesson
	var lines *protocol.LessonLines
	var unshown error
	for _, l := range lessons {
		var each func(*protocol.LessonLines)
		if t.Light {
			each = func(p *protocol.LessonLines) {
				if p == nil {
					return
				}
				t.mu.Lock()
				defer t.mu.Unlock()
				if !j.stop {
					j.st = protocol.Lesson{State: protocol.LessonFound, Lesson: p, More: true}
				}
			}
		}
		p, err := play(l, 0, each)
		if tc.Err() != nil { // which stops the teacher too
			return out, tc.Err()
		}
		if tc.Stopped() {
			return protocol.Lesson{State: protocol.LessonNone}, nil
		}
		if err != nil {
			if t.Light && j.on(t) { // some of it is on show: that stays, and says it was cut short
				return out, err
			}
			unshown = fmt.Errorf("turn %d can't be shown: %w", l.Pos.Turn, err)
			log.Printf("tutor: %v", unshown)
			continue
		}
		last := p.Best[len(p.Best)-1].View
		won := last.Over && last.Winner != nil && *last.Winner == fg.Seat
		log.Printf("tutor: turn %d: %.2f for %.2f, played out: won %v", l.Pos.Turn, l.BestWin, l.OwnWin, won)
		if won || show == nil {
			show, lines = l, p
		}
		if won {
			break
		}
	}
	if show == nil {
		return protocol.Lesson{State: protocol.LessonNone}, unshown
	}
	if !t.Light { // once more, now with the win chance of each position
		left, from := int64(len(lines.Own)+len(lines.Best)), tc.Asks.Load()
		n := left
		say := func(each int64) { at.Store(tc.Asks.Load()); togo.Store(left * each) }
		say(stepAsks)
		p, err := play(show, lessonGames, func(*protocol.LessonLines) {
			left = max(left-1, 0)
			say((tc.Asks.Load() - from) / max(n-left, 1))
		})
		if err != nil || tc.Stopped() {
			return protocol.Lesson{State: protocol.LessonNone}, err
		}
		if len(p.Best) == len(lines.Best) { // the bots answer the same again; if one ever did not, the line that was chosen is shown, without chances
			lines = p
		} else {
			log.Printf("tutor: the better line went another way: %d and %d positions", len(lines.Best), len(p.Best))
		}
	}
	return protocol.Lesson{State: protocol.LessonFound, Lesson: lines}, nil
}

// on says j has a lesson on show.
func (j *lessonJob) on(t *Tutor) bool {
	t.mu.Lock()
	defer t.mu.Unlock()
	return j.st.Lesson != nil
}

// lessonGames is how many imagined games are behind the win chance of a shown position.
const lessonGames = 400

// playLesson plays both lines of l out from the start of its play. g is the game at its beginning, games the imagined games behind each position's
// win chance (0: none is given). soFar, if set, gets the lesson as it grows, once there is more than the first position of the better line; and
// before that it hears nil for each position.
func playLesson(t *organic.Teacher, g *adapter.Game, fg host.FinishedGame, l *aline.Lesson, games int, soFar func(*protocol.LessonLines)) (*protocol.LessonLines, error) {
	at, from, err := toPlay(g, fg.Intents, l.At)
	if err != nil {
		return nil, err
	}
	real, err := aline.GameShuffles(at.Fork().(*adapter.Game), fg.Intents[from:])
	if err != nil {
		return nil, err
	}
	seat := uint8(fg.Seat)
	show := aline.Show{Games: games, Real: real, Bots: aline.BotsOf(fg.Policy, fg.Config.Seed)}
	out := &protocol.LessonLines{Turn: l.Pos.Turn, OwnWin: l.OwnWin, BestWin: l.BestWin}
	if soFar != nil {
		show.Each = func(protocol.LessonStep) { soFar(nil) }
	}
	if out.Own, err = aline.ShowLine(t, at.Fork().(*adapter.Game), seat, fg.Intents[from:], nil, true, show); err != nil {
		return nil, err
	}
	if soFar != nil {
		show.Each = func(p protocol.LessonStep) {
			next := *out // what was handed out before is not touched
			next.Best = append(next.Best, p)
			if out = &next; len(out.Best) > 1 {
				soFar(out)
			} else {
				soFar(nil)
			}
		}
	}
	best, err := aline.ShowLine(t, at, seat, fg.Intents[from:l.At], l.Best, false, show)
	if err != nil {
		return nil, err
	}
	return &protocol.LessonLines{Turn: out.Turn, OwnWin: out.OwnWin, BestWin: out.BestWin, Own: out.Own, Best: best}, nil
}

// toPlay is the game at the start of the play that answer at is part of, and that answer's number. g is the game at its beginning.
func toPlay(g *adapter.Game, ins []decision.Intent, at int) (*adapter.Game, int, error) {
	from, ahead := at, g.Fork().(*adapter.Game) // ahead finds the answer, and g then goes there: a game kept at every answer would be much memory
	for i, in := range ins[:at+1] {
		if p := ahead.Pending(); aline.NewPlay(p.Kind) && p.Player == ins[at].Player {
			from = i
		}
		if err := ahead.Submit(in); err != nil {
			return nil, 0, err
		}
	}
	for _, in := range ins[:from] {
		if err := g.Submit(in); err != nil {
			return nil, 0, err
		}
	}
	return g, from, nil
}
