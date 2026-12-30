package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// Seen hidden cards (exp 193, search worlds): which seats know the identity of
// an object that now lies in a hidden zone, so a search world dealt for a seat
// keeps what that seat has seen instead of shuffling it away.
//
// A seat knows a hidden object when:
//   - a choice showed it to that seat (scry, surveil, dig, a revealed hand ...):
//     the caller marks it with MarkSeen (organic marks what its encoder shows);
//   - it left a public zone (battlefield, graveyard, exile, stack, command) for
//     a hidden one: every seat saw it go;
//   - it left its owner's hand for a hidden zone (a card put back on top): its
//     owner put it there.
//
// Knowledge follows the object through hidden-to-hidden moves (a scried card
// that is drawn stays known to its owner; a card put on top stays known until
// it moves). It is forgotten when its library is shuffled (shuffleLib) and when
// cards go to the bottom in a random order (SeenForget at those sites). The
// marks live in a cold region, so they cost the fixed State nothing and are
// copied with every world. The engine itself never reads them: they change no
// rule and no observation, only what a search dealer keeps (search redeal,
// with search Options.KeepSeen).

var coldSeen = newCold[objBits]("seen", func(g *genPrep) int { return MaxSeats })

func (s *State) seenCold() []objBits { return coldSeen.of(s) }

// Known reports whether seat has seen object o where it now lies (always true
// for an object in a public zone, and for seat's own hand).
func (s *State) Known(o Obj, seat uint8) bool {
	if _, no := s.notObj(o); no {
		return true
	}
	ob := &s.objs[o]
	switch ob.zone {
	case kop.ZoneLibrary:
	case kop.ZoneHand:
		if ob.owner() == seat {
			return true
		}
	default:
		return true
	}
	c := s.seenCold()
	return int(seat) < len(c) && c[seat].has(o)
}

// MarkSeen records that seat has seen object o (a card in a hidden zone that a
// choice showed it).
func (s *State) MarkSeen(o Obj, seat uint8) {
	if int(o) >= MaxObj {
		return
	}
	if c := s.seenCold(); int(seat) < len(c) {
		c[seat].set(o)
	}
}

// SeenForget clears every seat's mark of o (o went somewhere none of them can
// follow: a random order at the bottom of a library).
func (s *State) SeenForget(o Obj) {
	if int(o) >= MaxObj {
		return
	}
	for i, c := 0, s.seenCold(); i < len(c); i++ {
		c[i].clr(o)
	}
}

// seenLeave (detach) updates o's marks as it leaves zone from: a public zone
// shows it to everyone; its owner's hand shows it to its owner.
func (s *State) seenLeave(o Obj, from kop.Zone) {
	c := s.seenCold()
	if c == nil || int(o) >= MaxObj {
		return
	}
	switch from {
	case kop.ZoneLibrary, kop.ZoneNone:
	case kop.ZoneHand:
		if p := s.objs[o].owner(); int(p) < len(c) {
			c[p].set(o)
		}
	default:
		for i := range c {
			c[i].set(o)
		}
	}
}

// seenShuffle (shuffleLib) forgets the positions of p's library.
func (s *State) seenShuffle(p uint8) {
	c := s.seenCold()
	if c == nil {
		return
	}
	pl := &s.pl[p]
	for i := pl.libLo; i < pl.libHi; i++ {
		o := pl.lib[i]
		for q := range c {
			c[q].clr(o)
		}
	}
}

// SeenHidden writes the objects of p's hand and library that seat knows into
// objs, with their cards into cards, and returns how many (at most len(objs)).
// With p == seat only the library counts (seat's own hand is never re-dealt).
func (s *State) SeenHidden(p, seat uint8, objs []Obj, cards []CardID) int {
	c := s.seenCold()
	if c == nil || int(seat) >= len(c) {
		return 0
	}
	b := &c[seat]
	pl := &s.pl[p]
	n := 0
	add := func(o Obj) {
		if n < len(objs) && n < len(cards) && b.has(o) {
			objs[n], cards[n] = o, s.objs[o].card
			n++
		}
	}
	if p != seat {
		for i := 0; i < int(pl.handN); i++ {
			add(pl.hand[i])
		}
	}
	for i := pl.libLo; i < pl.libHi; i++ {
		add(pl.lib[i])
	}
	return n
}

// RestoreSeen gives each of the n known objects objs[i] its card cards[i] back
// after p's hidden cards were re-dealt: by swapping cards with a hidden object
// of p that the deal gave cards[i], an unknown one if there is one, else a known
// one that has not got its own card back yet (exp 248: before, that case
// swapped with the seat's own hand or overwrote, so a world lost a card and
// doubled another). The library is asked before the hand, so a seat's own
// library deal keeps its cards and never touches its hand. Only a belief deal
// of an opponent that drew other cards overwrites. It returns how many were
// overwritten.
func (s *State) RestoreSeen(p uint8, objs []Obj, cards []CardID, n int) (overwritten int) {
	if n == 0 {
		return 0
	}
	pl := &s.pl[p]
	in := func(set []Obj, o Obj) bool {
		for _, k := range set {
			if k == o {
				return true
			}
		}
		return false
	}
	for i := 0; i < n; i++ {
		o, want := objs[i], cards[i]
		if s.objs[o].card == want {
			continue
		}
		var other Obj = NoObj
		find := func(zone, skip []Obj) {
			for _, q := range zone {
				if other == NoObj && q != o && s.objs[q].card == want && !in(skip, q) {
					other = q
				}
			}
		}
		lib, hand := pl.lib[pl.libLo:pl.libHi], pl.hand[:pl.handN]
		find(lib, objs[:n]) // unknown
		find(lib, objs[:i]) // known, its card not back yet
		find(hand, objs[:n])
		find(hand, objs[:i])
		if other != NoObj {
			s.dealCard(other, s.objs[o].card)
		} else {
			overwritten++
		}
		s.dealCard(o, want)
	}
	return overwritten
}

// HandObjs is player p's hand, in arrival order (read only: a view into s).
func (s *State) HandObjs(p uint8) []Obj { return s.pl[p].hand[:s.pl[p].handN] }
