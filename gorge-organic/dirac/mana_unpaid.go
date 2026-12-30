package dirac

import (
	"math/bits"
	"slices"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// Unpaid is a play that only mana keeps off a priority menu.
type Unpaid struct {
	Act  Action
	Cost kop.ManaCost
	// Missing is the mana that would let its player pay, what the sources and the pool make taken into account; zero when it can't be
	// said in one way.
	Missing kop.ManaCost
}

// UnpaidPlays appends to dst the plays of objects that accept takes which the player at priority would be offered with mana to spare and is
// not offered in now, its menu. They come from the engine's own menu on a copy of the game with keepPool mana of each kind floating, so a
// play without a target, or at the wrong time, is not among them. A play whose cost the planner can pay after all is left out: it is
// missing for some other reason, and naming mana would be false. rich is set to the copy's menu.
func (s *State) UnpaidPlays(now []Action, accept func(Obj) bool, rich *Decision, dst []Unpaid) (out []Unpaid) {
	if s.ctl != ctlPriority {
		return dst
	}
	n := len(dst)
	ws := keepStates.Get().(*[2]State)
	defer func() {
		if e := recover(); e != nil { // the copies are left half way through a step: say nothing about what can't be paid
			if DebugKeepMenu != nil {
				DebugKeepMenu(e)
			}
			out, rich.N = dst[:n], 0
			return
		}
		keepStates.Put(ws)
	}()
	w, x, p := &ws[0], &ws[1], s.prio
	w.CopyFrom(s)
	for c := range w.pl[p].pool {
		w.pl[p].pool[c] = keepPool
	}
	w.StepInto(rich)
	if rich.Kind != DkPriority || rich.Player != p {
		rich.N = 0
		return dst
	}
	for _, a := range rich.Options[:rich.N] {
		src := Obj(a.Source())
		if a.Kind() == AkPass || a.Kind() == AkPlayLand || slices.Contains(now, a) || !accept(src) {
			continue
		}
		cost := w.CastCost(a, x)
		if cost.Tb != 0 || cost.Snow != 0 {
			continue // not worded
		}
		// Replicate's cost is asked for once the cast has begun: until then it costs what the plain cast does.
		if more := s.k().t.Cards[s.objs[src].card].Multikicker; more.MV() != 0 && a.Mode() != 0 {
			plain := slices.IndexFunc(rich.Options[:rich.N], func(b Action) bool {
				return b.Kind() == AkCast && b.Mode() == 0 && Obj(b.Source()) == src
			})
			if plain >= 0 && w.CastCost(rich.Options[plain], x) == cost {
				cost = addCost(cost, more)
			}
		}
		if s.paysCost(p, cost, src, x) {
			continue
		}
		dst = append(dst, Unpaid{Act: a, Cost: cost, Missing: s.missingMana(p, a, cost, x)})
	}
	return dst
}

// paysCost reports whether seat p's pool and automatic payment cover cost, for the cast of o. x is scratch.
func (s *State) paysCost(p uint8, cost kop.ManaCost, o Obj, x *State) bool {
	cost.X = 0
	for i, h := range cost.Hyb {
		if h == 0 {
			continue
		}
		// each choice by itself: for a hybrid cost with no payable choice the planner falls back to a guess and reports a plan
		cost.Hyb[i] = 0
		for c := range cost.Pips {
			if h>>c&1 != 0 {
				y := cost
				y.Pips[c]++
				if s.paysCost(p, y, o, x) {
					return true
				}
			}
		}
		return false
	}
	if s.poolPays(p, &cost) {
		return true
	}
	x.CopyFrom(s)
	x.filtMemoReset()
	x.clearPlanSacWitness()
	pk := planner{try: true}
	x.tapForPK(x.k(), p, &cost, 0, o, false, false, &pk)
	return pk.found
}

// missingTries bounds the menus missingMana reads for one play.
const missingTries = 400

// missingMana is the least mana that would have the engine offer seat p the play a of this cost, found by adding mana to its pool: the
// part that may be of any kind as Generic, the rest as pips. When any split of two kinds does, as for {W/B}, the pips are hybrid. A cost
// with nothing single to name gives the zero cost. x is scratch.
func (s *State) missingMana(p uint8, a Action, cost kop.ManaCost, x *State) (miss kop.ManaCost) {
	var kinds []int
	any := -1
	for c := range cost.Pips {
		in := cost.Pips[c] != 0
		for _, h := range cost.Hyb {
			in = in || h>>c&1 != 0
		}
		if in {
			kinds = append(kinds, c)
		} else {
			any = c // the last one free: {C} when the cost asks for none
		}
	}
	var menu Decision
	offered := func(add *[kop.NumManaKinds]uint8) bool {
		x.CopyFrom(s)
		for c, n := range add {
			x.pl[p].pool[c] += n
		}
		x.StepInto(&menu)
		return slices.Contains(menu.Options[:menu.N], a)
	}
	tries := 0
	var hits [][kop.NumManaKinds]uint8
	var add [kop.NumManaKinds]uint8
	var spread func(i, left int)
	spread = func(i, left int) {
		if left > 0 && i < len(kinds) {
			for n := 0; n <= left; n++ {
				add[kinds[i]] = uint8(n)
				spread(i+1, left-n)
			}
			add[kinds[i]] = 0
			return
		}
		if left > 0 || tries >= missingTries {
			return
		}
		tries++
		if offered(&add) {
			hits = append(hits, add)
		}
	}
	for n := 1; n <= cost.MV(); n++ {
		if !offered(&[kop.NumManaKinds]uint8{uint8(n), uint8(n), uint8(n), uint8(n), uint8(n), uint8(n)}) {
			continue // not even with n of every kind
		}
		for named := 0; named <= n; named++ {
			if any < 0 && named < n {
				continue
			}
			add = [kop.NumManaKinds]uint8{}
			if any >= 0 {
				add[any] = uint8(n - named)
			}
			spread(0, named)
			if tries >= missingTries {
				return kop.ManaCost{}
			}
			if len(hits) == 0 {
				continue
			}
			miss.Generic = uint8(n - named)
			var used kop.ColorMask
			for _, h := range hits {
				for _, c := range kinds {
					if h[c] != 0 {
						used |= 1 << c
					}
				}
			}
			switch {
			case len(hits) == 1:
				for _, c := range kinds {
					miss.Pips[c] = hits[0][c]
				}
			case named <= len(miss.Hyb) && bits.OnesCount8(uint8(used)) == 2 && len(hits) == named+1:
				for i := range named {
					miss.Hyb[i] = used
				}
			default:
				return kop.ManaCost{}
			}
			return miss
		}
	}
	return miss
}
