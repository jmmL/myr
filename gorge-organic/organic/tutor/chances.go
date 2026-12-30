package tutor

import (
	"log"
	"time"

	"github.com/adams-shaun/gorge/organic"
	"github.com/adams-shaun/gorge/organic/aline"
	"github.com/adams-shaun/gorge/server/host"
	"github.com/adams-shaun/gorge/server/protocol"
)

// chances is how often a game is won from each of the person's turns, as far as that is counted.
type chances struct {
	turns   []protocol.TurnChance // last turn first
	all     bool
	broke   bool // the count failed: no more is to be had
	running bool
	asked   time.Time
	left    bool   // the count under way is to end; what it has stays
	stop    func() // ends its imagined games, once it has any
}

// yield ends a count that is under way: a search goes first, and the next question after the chances goes on with them. t.mu is held.
func (c *chances) yield() {
	c.left = c.running
	if c.left && c.stop != nil {
		c.stop()
	}
}

// chanceDeals is how many imagined games are behind each turn's win chance; they are cut short and scored as in a first look (aline.TeachWork.Horizon).
const chanceDeals = 128

// Chances is how often the person wins game key from the beginning of each of their turns, last turn first. The first call begins the count, which
// waits while a search is under way.
func (t *Tutor) Chances(key string, g host.FinishedGame) protocol.Lesson {
	t.mu.Lock()
	defer t.mu.Unlock()
	c := t.won[key]
	if c == nil {
		for k, o := range t.won {
			o.yield()
			if len(t.won) >= tutorKept {
				delete(t.won, k)
			}
		}
		c = &chances{}
		t.won[key] = c
	}
	c.asked = time.Now()
	if !c.all && !c.running {
		select {
		case t.busy <- struct{}{}:
			c.running, c.left = true, false
			go t.count(c, g)
		default:
		}
	}
	state := protocol.LessonReady
	if c.broke {
		state = protocol.LessonFailed
	}
	return protocol.Lesson{State: state, Chances: append([]protocol.TurnChance(nil), c.turns...), More: !c.all}
}

func (t *Tutor) count(c *chances, g host.FinishedGame) {
	began, failed := time.Now(), false
	defer func() {
		if r := recover(); r != nil {
			log.Printf("tutor: chances: panic: %v", r)
			failed = true
		}
		<-t.busy
		t.mu.Lock()
		defer t.mu.Unlock()
		c.running, c.stop = false, nil
		if failed { // no more is to be had, and nothing is shown in its place
			c.all, c.broke = true, true
		}
		log.Printf("tutor: the win chances of %d turns in %.1f s, all %v", len(c.turns), time.Since(began).Seconds(), c.all)
	}()
	s, err := t.search(g)
	if err != nil {
		log.Printf("tutor: chances: %v", err)
		failed = true
		return
	}
	t.mu.Lock()
	if c.left {
		t.mu.Unlock()
		return
	}
	c.stop = s.Stop
	done := map[int]bool{}
	for _, w := range c.turns {
		done[w.Turn] = true
	}
	t.mu.Unlock()
	s.Horizon = aline.DefaultTeachWork.Horizon
	first := aline.TurnsOf(s.choices)
	for i := len(first) - 1; i >= 0; i-- {
		at := first[i]
		if done[at.Pos.Turn] {
			continue
		}
		w := s.Compare(&at.Pos, [][]organic.TeachMove{nil}, chanceDeals, uint64(at.At)+3<<40)
		if s.Stopped() {
			if err := s.Err(); err != nil {
				log.Printf("tutor: chances: %v", err)
				failed = true
			}
			return
		}
		win, _ := w[0].Mean()
		t.mu.Lock()
		c.turns = append(c.turns, protocol.TurnChance{Turn: at.Pos.Turn, Win: win})
		if time.Since(c.asked) > t.Idle {
			t.mu.Unlock()
			return
		}
		t.mu.Unlock()
	}
	t.mu.Lock()
	c.all = true
	t.mu.Unlock()
}
