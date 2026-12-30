package oracle

import (
	"errors"
	"fmt"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// Chooser answers the kernel's decisions of one game: a player that reads the
// kernel's state, as the trained bots do. The answer is one of d's options.
type Chooser interface {
	Pick(s *dirac.State, d *dirac.Decision) (dirac.Action, error)
}

// ChooserFor starts a Chooser for one game on tbl.
type ChooserFor func(tbl *kop.Table, seed uint64) (Chooser, error)

// WithChooser returns mk and a policy that answers every seat's decision with a
// Chooser on the kernel's state, so that the lockstep plays the games the
// Chooser would. The two share one game: build a pair for each game. The
// wrapped factory refuses a side that is not the dirac kernel side.
func WithChooser(mk SideFactory, start ChooserFor) (SideFactory, Policy) {
	p := &chooserPol{}
	return func(m *Matchup, seed uint64) (Side, error) {
		side, err := mk(m, seed)
		if err != nil {
			return nil, err
		}
		r, ok := side.(*realSide)
		if !ok {
			CloseSide(side)
			return nil, errors.New("a chooser needs the dirac kernel side")
		}
		p.r = r
		if p.c, err = start(r.tbl, seed); err != nil {
			CloseSide(side)
			return nil, err
		}
		return side, nil
	}, p
}

type chooserPol struct {
	r *realSide
	c Chooser
}

// Pick implements Policy. A failed choice panics: the lockstep reports it as
// the policy's.
func (p *chooserPol) Pick(c *PickCtx) Canon {
	if done, ok := affordableDone(c.D); ok {
		return done // a per-target-priced ask closes once the affordable picks are spent (AffordableTargetPolicy)
	}
	r := p.r
	a, err := p.c.Pick(&r.s, &r.d)
	if err != nil {
		panic(fmt.Sprintf("oracle: chooser: %v", err))
	}
	x := r.canon(a)
	for _, o := range c.D.Options {
		if o == x {
			return x
		}
	}
	panic(fmt.Sprintf("oracle: chooser: %v is not offered", x))
}

// CloseChooser ends the game's Chooser when it holds something (a Close method).
func CloseChooser(p Policy) {
	if c, ok := p.(*chooserPol); ok {
		if x, ok := c.c.(interface{ Close() }); ok {
			x.Close()
		}
	}
}
