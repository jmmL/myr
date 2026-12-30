package tutor

import (
	"fmt"
	"strings"
	"time"

	"github.com/adams-shaun/gorge/organic"
)

// stages adds up what each part of a search takes.
type stages struct {
	t     *organic.Teacher
	names []string
	sum   map[string]*stage
	now   string
	since time.Time
	asks  int64
}

type stage struct {
	took time.Duration
	asks int64
	n    int
}

func newStages(t *organic.Teacher) *stages { return &stages{t: t, sum: map[string]*stage{}} }

// begin ends the part under way and begins another ("": none).
func (s *stages) begin(name string) {
	if s.now != "" {
		p := s.sum[s.now]
		if p == nil {
			p = &stage{}
			s.sum[s.now], s.names = p, append(s.names, s.now)
		}
		p.took, p.asks, p.n = p.took+time.Since(s.since), p.asks+s.t.Asks.Load()-s.asks, p.n+1
	}
	s.now, s.since, s.asks = name, time.Now(), s.t.Asks.Load()
}

func (s *stages) String() string {
	var out []string
	for _, n := range s.names {
		p := s.sum[n]
		out = append(out, fmt.Sprintf("%s %d times %.1f s %dk answers", n, p.n, p.took.Seconds(), p.asks/1000))
	}
	return strings.Join(append(out, fmt.Sprintf("network %.1f s in %d batches", time.Duration(s.t.NetTime.Load()).Seconds(), s.t.Batches.Load())), "; ")
}
