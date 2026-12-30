package dirac

import (
	"math/bits"
	"slices"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// Config.KeepBest is how a person's seat pays: among the payments of least irreversible cost, the one that leaves the most
// valuable plays open until that player's next untap step, when every land untaps again. The plays are whatever the engine would
// offer that player with mana to spare, each at the cost it would charge (mana_keepplays.go).
//
//   - A play counts only while it can still be made: a sorcery-speed one needs a main phase of this turn.
//   - Plays are priced together, not one by one: two cards that need the same land are not both open.
//   - One card may be played in several ways (cast, kicked, bestowed, cycled), of which one can be used.
//   - Which plays the player will want is unknown, so a payment's value is the average, over the sets of plays they might want
//     (keepQ), of the best part of that set the remaining sources pay for. This keeps a choice of cards open where it costs nothing.
//   - A creature tapped for mana cannot attack or block, which costs (1 + power) / 2. The other sources cost nothing.
//   - An unused land drop is counted: a land in hand that enters untapped will add its mana.
//
// Then come the value without that land, fewer sources, less wasted mana, more colours left and more flexible sources left, and gorge's
// last key. The weights are guesses; which play they favour seldom matters, since one payment mostly leaves everything open that
// another does. Of the hands and graveyards it reads only the payer's. Where the search gives way to limitPlan (planLimitUnits sources and
// more), gorge's keys decide. A painland left counts for its colours too.

// keepMax is the most plays priced together, and keepWays the most ways to make them.
const (
	keepMax  = 8
	keepWays = 10
)

// keepSups is the most ways of choosing colours looked at for the sources that make several mana of one colour.
const keepSups = 25

// keepQ is the chance, in quarters, that the player wants a play of each kind.
const (
	keepQSorcery = 3
	keepQInstant = 2
	keepQAbility = 1
)

// keepWay is one way to make a play.
type keepWay struct {
	need  [64]uint8 // by set of mana kinds: the pips only those kinds can pay
	pips  [14]uint8 // the pips' sets of kinds
	np    uint8
	total uint8
	w     uint8 // its value
	g     uint8 // the play it makes
}

// keepMana is, by set of mana kinds, how much mana some sources can make of those kinds.
type keepMana [64]uint8

type keepBest struct {
	n     int            // plays
	q     [keepMax]uint8 // the chance each is wanted, in quarters
	nw    int            // ways
	way   [keepWays]keepWay
	need  [1 << keepWays][64]uint8 // way's needs, summed over each set of ways
	total [1 << keepWays]uint16
	w     [1 << keepWays]int32
	plays [1 << keepWays]uint8 // the plays a set of ways makes
	twice [1 << keepWays]bool  // it makes one of them twice
	p     [1 << keepMax]int32  // the chance that exactly this set of plays is wanted, in units of 4^-n
	lands [4]uint8             // the masks of the lands that could still be played untapped
	nland int
	power [maxTypes]int32 // 1 + the largest power of a type's creatures; 0 for no creature
	pain  [maxTypes]uint8 // the colours a type's sources also make, for damage
	ask   [64]bool        // the sets of kinds value must look at: the unions of the pips' own sets
	memo  map[keepMana]int
}

func (s *State) keepBestOn(p uint8) bool { return s.keepM>>(p+4)&1 != 0 }

// ClearKeepBest returns every seat to gorge's payments. A bot measured under them clears its copy of a live position, so its
// imagined games pay as they did then.
func (s *State) ClearKeepBest() { s.keepM &= 15 }

// keepBestPlays reads the plays that seat p could still make once it has paid for exclude (NoObj: for an ability).
func (s *State) keepBestPlays(k *prep, p uint8, pk *planner, exclude Obj) {
	if pk.dry && pk.try {
		return // a probe asks whether a payment exists. Other dry plans are paid by a later one, which must be the same.
	}
	kb := &keepBest{memo: map[keepMana]int{}}
	pk.kb = kb
	var l keepList
	s.keepPlays(k, p, exclude, &l)
	for _, m := range l.lands {
		kb.addLand(m)
	}
	kb.choose(l.plays)
	kb.sum()
}

// choose takes the most valuable plays, each in its cheapest way, and then the best of their other ways, as far as there is room.
func (kb *keepBest) choose(plays []keepOption) {
	best := func(o *keepOption) int {
		w := uint8(0)
		for i := range o.ways {
			w = max(w, o.ways[i].w)
		}
		return int(w) * int(o.q)
	}
	slices.SortStableFunc(plays, func(a, b keepOption) int { return best(&b) - best(&a) })
	plays = plays[:min(len(plays), keepMax)]
	kb.n = len(plays)
	var more []keepWay
	for g := range plays {
		o := &plays[g]
		kb.q[g] = o.q
		slices.SortStableFunc(o.ways, func(a, b keepWay) int { return int(a.total) - int(b.total) })
		for i := range o.ways {
			o.ways[i].g = uint8(g)
		}
		kb.way[kb.nw] = o.ways[0]
		kb.nw++
		more = append(more, o.ways[1:]...)
	}
	slices.SortStableFunc(more, func(a, b keepWay) int { return int(b.w)*int(kb.q[b.g]) - int(a.w)*int(kb.q[a.g]) })
	kb.nw += copy(kb.way[kb.nw:], more)
}

// setCost fills the needs of c. {X} is priced at 1; a monocoloured hybrid cost ({2/W}) has no such needs, and it reports false.
func (y *keepWay) setCost(c *kop.ManaCost) bool {
	if c.Tb != 0 || c.Snow != 0 {
		return false
	}
	y.total = c.Generic + c.X
	for i, n := range c.Pips {
		if n > 0 {
			y.pip(1<<i, n)
		}
	}
	for _, h := range c.Hyb {
		if h != 0 {
			y.pip(uint8(h)&63, 1)
		}
	}
	return true
}

// pip adds n pips that any kind of mask pays.
func (y *keepWay) pip(mask, n uint8) {
	y.total += n
	y.pips[y.np] = mask
	y.np++
	for set := range y.need {
		if mask&^uint8(set) == 0 {
			y.need[set] += n
		}
	}
}

// covers reports whether whatever pays for z pays for y, which is worth as much.
func (y *keepWay) covers(z *keepWay) bool {
	if y.w < z.w || y.total > z.total {
		return false
	}
	for m := range y.need {
		if y.need[m] > z.need[m] {
			return false
		}
	}
	return true
}

func (kb *keepBest) addLand(m uint8) {
	for _, l := range kb.lands[:kb.nland] {
		if l == m {
			return
		}
	}
	if kb.nland < len(kb.lands) {
		kb.lands[kb.nland] = m
		kb.nland++
	}
}

// sum fills the tables over sets of ways and of plays.
func (kb *keepBest) sum() {
	for i := range kb.way[:kb.nw] {
		y := &kb.way[i]
		for _, m := range y.pips[:y.np] {
			if !kb.ask[m] {
				was := kb.ask
				kb.ask[m] = true
				for u, on := range was {
					if on {
						kb.ask[uint8(u)|m] = true
					}
				}
			}
		}
		for a := 0; a < 1<<i; a++ {
			b := a | 1<<i
			for m := range y.need {
				kb.need[b][m] = kb.need[a][m] + y.need[m]
			}
			kb.total[b] = kb.total[a] + uint16(y.total)
			kb.w[b] = kb.w[a] + int32(y.w)
			kb.plays[b] = kb.plays[a] | 1<<y.g
			kb.twice[b] = kb.twice[a] || kb.plays[a]>>y.g&1 != 0
		}
	}
	kb.p[0] = 1
	for i, q := range kb.q[:kb.n] {
		for a := 0; a < 1<<i; a++ {
			kb.p[a|1<<i] = kb.p[a] * int32(q)
			kb.p[a] *= int32(4 - q)
		}
	}
}

// value is the expected value of the plays that the best of sups pays for, in units of 4^-n. By Hall's theorem a cost is payable when no
// set of kinds is asked for more than the sources can make of it. More than the whole need of a set of kinds is as good as the need.
func (kb *keepBest) value(sups []keepMana) int {
	all := 1<<kb.nw - 1
	for i := range sups {
		sup := &sups[i]
		for m := range sup {
			switch {
			case m == 63:
				sup[m] = uint8(min(uint16(sup[m]), kb.total[all]))
			case kb.ask[m]:
				sup[m] = min(sup[m], kb.need[all][m])
			default:
				sup[m] = 0
			}
		}
	}
	if len(sups) == 1 {
		if v, ok := kb.memo[sups[0]]; ok {
			return v
		}
	}
	var best [1 << keepMax]int32 // by set of plays: the most one payable set of ways makes of it
	var paid [1 << keepWays]bool
	paid[0] = true
	for a := 1; a <= all; a++ {
		if kb.twice[a] || !paid[a&(a-1)] {
			continue
		}
		for i := range sups {
			if kb.pays(a, &sups[i]) {
				paid[a] = true
				best[kb.plays[a]] = max(best[kb.plays[a]], kb.w[a])
				break
			}
		}
	}
	v := 0
	for a := 1; a < 1<<kb.n; a++ {
		for i := 0; i < kb.n; i++ {
			if a>>i&1 != 0 {
				best[a] = max(best[a], best[a&^(1<<i)])
			}
		}
		v += int(kb.p[a]) * int(best[a])
	}
	if len(sups) == 1 {
		kb.memo[sups[0]] = v
	}
	return v
}

func (kb *keepBest) pays(a int, sup *keepMana) bool {
	if kb.total[a] > uint16(sup[63]) {
		return false
	}
	need := &kb.need[a]
	for m, on := range kb.ask {
		if on && need[m] > sup[m] {
			return false
		}
	}
	return true
}

// keepSupply adds n mana, each of any one kind of mask, to sup.
func keepSupply(sup *keepMana, mask, n uint8) {
	for m := 1; m < 64; m++ {
		if mask&uint8(m) != 0 || m == 63 {
			sup[m] = uint8(min(int(sup[m])+int(n), 255))
		}
	}
}

// keepSupplies is what the sources that the current count vector leaves can make. A source that makes several mana of one colour of its
// choice (Gilded Lotus) gives a supply for each colour, up to keepSups in all; past that it counts for one mana of any colour and
// the rest for generic costs alone.
func (pk *planner) keepSupplies(buf *[keepSups]keepMana) []keepMana {
	sups := buf[:1]
	sups[0] = keepMana{}
	give := func(mask, n uint8) {
		for i := range sups {
			keepSupply(&sups[i], mask, n)
		}
	}
	kb := pk.kb
	for t := 0; t < pk.nt; t++ {
		ty := &pk.types[t]
		if ty.inert || ty.alt || ty.nocol { // alt: the painful twin of a type counted once
			continue
		}
		used, mask := ty.k, ty.mask
		if ty.n == 1 {
			mask |= kb.pain[t]
		}
		if ty.pair != 0 {
			used += pk.types[ty.pair-1].k
		}
		if used >= ty.avail {
			continue
		}
		left := ty.avail - used
		for c, x := range ty.xv {
			if x != 0 {
				give(1<<c, left*x)
			}
		}
		if ty.n < 2 || ty.dist || mask&(mask-1) == 0 {
			give(mask, left*ty.n)
			continue
		}
		for ; left > 0; left-- {
			kinds := bits.OnesCount8(mask)
			if len(sups)*kinds > keepSups {
				give(mask, 1)
				give(0, ty.n-1)
				continue
			}
			was := len(sups)
			sups = buf[:was*kinds]
			for i := was; i < len(sups); i++ {
				sups[i] = sups[i%was]
			}
			i := 0
			for m := mask; m != 0; m &= m - 1 {
				for end := i + was; i < end; i++ {
					keepSupply(&sups[i], m&-m, ty.n)
				}
			}
		}
	}
	return sups
}

// keepBestKey is consider's key for the current count vector.
func (pk *planner) keepBestKey(irr, size, surplus, flex, colours int) [7]int {
	kb := pk.kb
	if !pk.found { // the first payment of a phase, whose types are new
		pk.keepTypes()
	}
	if pk.found && irr > pk.bestKey[0] {
		return [7]int{irr} // already worse
	}
	tapped := 0
	for t := 0; t < pk.nt; t++ {
		tapped += int(pk.types[t].k) * int(kb.power[t])
	}
	var buf, with [keepSups]keepMana
	sups := pk.keepSupplies(&buf)
	drop := 0
	for _, l := range kb.lands[:kb.nland] {
		n := copy(with[:], sups)
		for i := range with[:n] {
			keepSupply(&with[i], l, 1)
		}
		drop = max(drop, kb.value(with[:n]))
	}
	now := kb.value(sups) // last: it cuts sups down to the need
	drop = max(drop, now)
	return [7]int{irr, tapped<<(2*kb.n) - 2*drop, -now, size, surplus, -colours, flex}
}

// keepTypes reads the power of each type's creatures and the colours its painlands add. Sources of one type that differ in those colours
// can't be told apart by a count, so only the colours they share are noted.
func (pk *planner) keepTypes() {
	kb := pk.kb
	kb.power, kb.pain = [maxTypes]int32{}, [maxTypes]uint8{}
	var seen [maxTypes]bool
	for u := 0; u < pk.nu; u++ {
		t, sl := pk.utyp[u], pk.units[u]
		if pk.types[t].creat {
			kb.power[t] = max(kb.power[t], int32(1+max(pk.gate.power(pk.gateK, sl), 0)))
		}
		colours := uint8(0)
		if pc := pk.gate.manaPCAt(pk.gateK, sl); pc.painCol != 0 && !pc.painOnly && !restrLifePair(pc) && int(pc.painN) < min(pk.life, pk.gate.srcLife(pk.gateK, pk.gate.perms[sl].ctrl, pc)) {
			colours = uint8(pc.painCol) & 63
		}
		if seen[t] {
			colours &= kb.pain[t]
		}
		kb.pain[t], seen[t] = colours, true
	}
}
