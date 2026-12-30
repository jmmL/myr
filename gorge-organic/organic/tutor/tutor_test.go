package tutor

import (
	"errors"
	"fmt"
	"sync/atomic"
	"testing"
	"time"

	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/server/host"
	"github.com/adams-shaun/gorge/server/protocol"
)

// brokenEngine starts no game; hold, if set, keeps a start waiting.
type brokenEngine struct {
	game.Engine
	starts atomic.Int32
	hold   chan struct{}
}

func (e *brokenEngine) New(game.Config) (game.Game, error) {
	e.starts.Add(1)
	if e.hold != nil {
		<-e.hold
	}
	return nil, errors.New("no game")
}

func until(t *testing.T, what string, ok func() bool) {
	t.Helper()
	for end := time.Now().Add(10 * time.Second); !ok(); time.Sleep(time.Millisecond) {
		if time.Now().After(end) {
			t.Fatal(what)
		}
	}
}

func TestAFailedSearchIsTriedAgain(t *testing.T) {
	e := &brokenEngine{}
	tu := New(nil)
	g := host.FinishedGame{Engine: e}
	for n := int32(1); n <= 3; n++ {
		if st := tu.Lesson("a", g).State; st != protocol.LessonLooking {
			t.Fatalf("try %d begins as %q", n, st)
		}
		until(t, "the search did not fail", func() bool {
			tu.mu.Lock()
			defer tu.mu.Unlock()
			return tu.jobs["a"].st.State == protocol.LessonFailed
		})
		if e.starts.Load() != n {
			t.Fatalf("%d starts after %d tries", e.starts.Load(), n)
		}
	}
}

// Searches that were left are forgotten, and never begin if they still waited for their turn; those with an answer are kept.
func TestLeftSearchesAreForgotten(t *testing.T) {
	e := &brokenEngine{hold: make(chan struct{})}
	tu := New(nil)
	tu.jobs["done"] = &lessonJob{st: protocol.Lesson{State: protocol.LessonNone}}
	for i := range 50 {
		k := fmt.Sprint(i)
		tu.Lesson(k, host.FinishedGame{Engine: e})
		if i == 0 {
			until(t, "no search began", func() bool { return e.starts.Load() == 1 })
		}
		tu.Leave(k)
	}
	tu.Leave("done")
	tu.Leave("never asked")
	tu.mu.Lock()
	n, kept := len(tu.jobs), tu.jobs["done"]
	tu.mu.Unlock()
	if n > 2 || kept == nil || kept.stop {
		t.Fatalf("%d searches kept (the finished one: %+v)", n, kept)
	}
	close(e.hold)
	time.Sleep(50 * time.Millisecond)
	if e.starts.Load() != 1 {
		t.Fatalf("%d searches began, want the first alone", e.starts.Load())
	}
}

// A lesson that is still being played out can be left too, and one that is all there stays.
func TestALessonStillPlayedOutCanBeLeft(t *testing.T) {
	tu := New(nil)
	lines := &protocol.LessonLines{}
	tu.jobs["more"] = &lessonJob{st: protocol.Lesson{State: protocol.LessonFound, Lesson: lines, More: true}}
	tu.jobs["all"] = &lessonJob{st: protocol.Lesson{State: protocol.LessonFound, Lesson: lines}}
	tu.Leave("more")
	tu.Leave("all")
	if !tu.jobs["more"].stop || tu.jobs["all"].stop {
		t.Fatalf("stopped: %v and %v, want the first alone", tu.jobs["more"].stop, tu.jobs["all"].stop)
	}
}

// A paused search says so, goes on when told to, and ends when it is left or another game's search begins.
func TestAPausedSearch(t *testing.T) {
	for _, c := range []struct {
		name string
		do   func(*Tutor)
		on   bool
	}{
		{"harder", func(tu *Tutor) { tu.Harder("a") }, true},
		{"left", func(tu *Tutor) { tu.Leave("a") }, false},
		{"another game", func(tu *Tutor) { tu.Lesson("b", host.FinishedGame{Engine: &brokenEngine{}}) }, false},
	} {
		tu := New(nil)
		j := &lessonJob{asked: time.Now(), st: protocol.Lesson{State: protocol.LessonLooking}, wake: make(chan struct{}, 1)}
		tu.jobs["a"] = j
		tu.Harder("a") // not paused yet: nothing to let go on
		on := make(chan bool)
		tu.busy <- struct{}{} // as a search holds it
		go func() { on <- tu.pause(j) }()
		until(t, c.name+": no pause", func() bool {
			tu.mu.Lock()
			defer tu.mu.Unlock()
			return j.paused()
		})
		if len(tu.busy) != 0 {
			t.Errorf("%s: a paused search keeps others waiting", c.name)
		}
		c.do(tu)
		got := <-on
		if c.on != j.holds || c.on && len(tu.busy) != 1 {
			t.Errorf("%s: it goes on without its turn", c.name)
		}
		if got != c.on {
			t.Errorf("%s: goes on %v, want %v", c.name, got, c.on)
		}
		if c.on && j.st.State != protocol.LessonLooking {
			t.Errorf("%s: %+v", c.name, j.st)
		}
	}
}

// A search that was waiting already when another one paused ends that one as soon as it is asked after.
func TestAPausedSearchGivesWay(t *testing.T) {
	tu := New(nil)
	paused, waiting := protocol.Lesson{State: protocol.LessonNone, More: true}, protocol.Lesson{State: protocol.LessonLooking}
	tu.jobs["a"], tu.jobs["b"] = &lessonJob{st: paused, wake: make(chan struct{}, 1)}, &lessonJob{st: waiting}
	a := tu.jobs["a"]
	if tu.Lesson("a", host.FinishedGame{}); a.stop {
		t.Fatal("asking after a paused search ended it")
	}
	if tu.Lesson("b", host.FinishedGame{}); !a.stop || len(a.wake) != 1 {
		t.Fatalf("the paused search: stopped %v, %d wake-ups", a.stop, len(a.wake))
	}
}

// A search ends the count of win chances that is under way, also before its first imagined game; what is counted stays, and a count that fails is not begun again.
func TestASearchGoesBeforeTheChances(t *testing.T) {
	e := &brokenEngine{hold: make(chan struct{})}
	tu := New(nil)
	g := host.FinishedGame{Engine: e}
	if l := tu.Chances("a", g); !l.More || l.State != protocol.LessonReady {
		t.Fatalf("got %+v", l)
	}
	until(t, "no count began", func() bool { return e.starts.Load() == 1 })
	c := tu.won["a"]
	stopped := false
	c.stop = func() { stopped = true }
	tu.Lesson("b", g)
	if !c.left || !stopped {
		t.Fatalf("the count goes on: left %v, stopped %v", c.left, stopped)
	}
	close(e.hold)
	until(t, "a failed count does not end", func() bool { return !tu.Chances("a", g).More })
	if l := tu.Chances("a", g); l.State != protocol.LessonFailed {
		t.Fatalf("after a failed count: %+v", l)
	}
	if n := e.starts.Load(); n > 2 {
		t.Fatalf("%d starts", n)
	}
}

// A lesson on show outlives a fault in what was still to come.
func TestAFaultKeepsTheLessonOnShow(t *testing.T) {
	tu := New(nil)
	lines := &protocol.LessonLines{Turn: 7}
	j := &lessonJob{asked: time.Now(), st: protocol.Lesson{State: protocol.LessonFound, Lesson: lines, More: true}}
	tu.look(j, host.FinishedGame{Engine: &brokenEngine{}})
	if j.st.State != protocol.LessonFound || j.st.Lesson != lines || j.st.More {
		t.Fatalf("after the fault: %+v", j.st)
	}
}

// With no game to time, the page is told no time rather than a wrong one.
func TestNoTimeWithoutAGame(t *testing.T) {
	if st := New(nil).Ready(host.FinishedGame{Engine: &brokenEngine{}}); st.State != protocol.LessonReady || st.Least != 0 || st.Most != 0 {
		t.Fatalf("got %+v", st)
	}
}
