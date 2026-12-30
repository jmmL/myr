//go:build mistake122

package organic

// Experiment 122. This driver reuses the raw policy sampler in search.go and
// keeps intervention rules on the encoded observation side of the boundary.

import (
	"encoding/json"
	"fmt"
	"io"
	"math"
	"math/bits"
	"runtime"
	"slices"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
)

const (
	mistakeBurn = iota
	mistakeBlock
	mistakeAttack
	mistakeDevelop
	mistakeDelay
	mistakeFamilies
)

var mistakeNames = [mistakeFamilies]string{"burn-face", "clean-block", "open-attack", "main2-creature", "delay-creature"}

type mistakeView struct {
	Row
	cards *CardTables // common public FDN card catalogue
}

func (v mistakeView) tok(t int) ([]int32, []float32) {
	return v.TokI[(t-1)*TokNI : t*TokNI], v.TokF[(t-1)*TokNF : t*TokNF]
}

func (v mistakeView) option(j int) []int32 {
	return v.OptI[j*OptNI : (j+1)*OptNI]
}

func (v mistakeView) name(c int32) string {
	if c <= 0 {
		return ""
	}
	return v.cards.Names[c-1]
}

func (v mistakeView) creature(c int32) bool {
	return c > 0 && v.cards.CardF[int(c-1)*CardNF+bits.TrailingZeros32(uint32(kop.TCreature))] != 0
}

func (v mistakeView) mode(j int) float32 {
	return v.OptF[j*OptNF]
}

func (v mistakeView) turn() int                { return int(math.Round(float64(v.GloF[0] * 20))) }
func (v mistakeView) phase() kop.Step          { return kop.Step(v.GloI[2] - 1) }
func (v mistakeView) kind() dirac.DecisionKind { return dirac.DecisionKind(v.GloI[0]) }

// Treat matching copies/modes as the same move for the comparisons. Distinct
// board roles, marked damage, stats, counters and flags remain distinct.
func (v mistakeView) sameMove(a, b int) bool {
	if a == b {
		return true
	}
	oa, ob := v.option(a), v.option(b)
	if oa[0] != ob[0] || oa[3] != ob[3] || oa[4] != ob[4] || v.mode(a) != v.mode(b) {
		return false
	}
	for _, field := range []int{1, 2} {
		u, w := int(oa[field]), int(ob[field])
		if u == w {
			continue
		}
		if u <= 2 || w <= 2 {
			return false
		}
		ui, uf := v.tok(u)
		wi, wf := v.tok(w)
		if ui[0] == 0 || uf[13] != 0 || wf[13] != 0 || uf[14] != 0 || wf[14] != 0 ||
			uf[24] != 0 || wf[24] != 0 || !slices.Equal(ui, wi) || !slices.Equal(uf, wf) {
			return false
		}
	}
	return true
}

// Candidate choice is frozen independently of both logits and continuation.
// Rank on visible stats, then card names. Ties keep the first offered option.
func (v mistakeView) candidate(family int) int {
	best, rank, tie := -1, float32(-1), ""
	switch family {
	case mistakeBurn:
		if v.kind() != dirac.DkTarget || v.name(v.GloI[3]) != "Burst Lightning" ||
			v.GloF[14] <= 0 || v.GloF[14] > 0.10 {
			return -1
		}
		for j := 0; j < v.NOpt; j++ {
			if o := v.option(j); o[0] == int32(dirac.AkTarget) && o[2] == 2 {
				return j
			}
		}
	case mistakeDevelop:
		if v.kind() != dirac.DkPriority || v.phase() != kop.StepMain2 || v.GloF[1] != 1 || v.GloF[8] != 0 {
			return -1
		}
		for j := 0; j < v.NOpt; j++ {
			o := v.option(j)
			if o[0] != int32(dirac.AkCast) || o[1] <= 2 || v.mode(j) != 0 {
				continue
			}
			i, _ := v.tok(int(o[1]))
			if i[1] != ZHand || !v.creature(i[0]) {
				continue
			}
			mana, name := v.cards.CardF[int(i[0]-1)*CardNF+30], v.name(i[0])
			if mana > rank || mana == rank && name < tie {
				best, rank, tie = j, mana, name
			}
		}
	case mistakeDelay:
		if v.kind() != dirac.DkPriority || v.phase() != kop.StepMain1 || v.GloF[1] != 1 || v.GloF[8] != 0 {
			return -1
		}
		ready := false
		for t := 3; t <= v.NTok; t++ {
			i, f := v.tok(t)
			haste, defender := 31+bits.TrailingZeros32(uint32(kop.KwHaste)), 31+bits.TrailingZeros32(uint32(kop.KwDefender))
			ready = ready || i[1] == ZBattlefield && i[2] == 0 && f[19] > 0 && f[12] == 0 &&
				(f[15] == 0 || f[haste] != 0) && f[defender] == 0
		}
		if !ready {
			return -1
		}
		pass, cast := -1, false
		for j := 0; j < v.NOpt; j++ {
			if dirac.ActionKind(v.option(j)[0]) == dirac.AkPass {
				pass = j
			}
			cast = cast || v.nonHasteCast(j) != ""
		}
		if cast {
			return pass
		}
	case mistakeAttack:
		if v.kind() != dirac.DkAttackers || v.GloF[8] != 0 {
			return -1
		}
		for t := 3; t <= v.NTok; t++ {
			i, f := v.tok(t)
			if i[1] == ZBattlefield && i[2] == 1 && f[12] == 0 &&
				(v.creature(i[0]) || f[20] > 0 || f[16] != 0) {
				return -1
			}
		}
		for j := 0; j < v.NOpt; j++ {
			o := v.option(j)
			if o[0] != int32(dirac.AkAttack) || o[1] <= 2 || o[2] != 2 {
				continue
			}
			i, f := v.tok(int(o[1]))
			name := v.name(i[0])
			if f[19] > 0 && (f[19] > rank || f[19] == rank && name < tie) {
				best, rank, tie = j, f[19], name
			}
		}
	case mistakeBlock:
		if v.kind() != dirac.DkBlockers || v.GloF[8] != 0 {
			return -1
		}
		for j := 0; j < v.NOpt; j++ {
			o := v.option(j)
			if o[0] != int32(dirac.AkBlock) || o[1] <= 2 || o[2] <= 2 {
				continue
			}
			bi, bf := v.tok(int(o[1]))
			ai, af := v.tok(int(o[2]))
			if ai[0] == 0 || bi[0] == 0 || af[16] != 0 || bf[16] != 0 || af[19] <= 0 ||
				bf[19]+af[18]+0.001 < af[20] || af[19]+bf[18]+0.001 >= bf[20] {
				continue
			}
			const unusual = kop.KwFirstStrike | kop.KwDoubleStrike | kop.KwDeathtouch |
				kop.KwIndestructible | kop.KwProtectionAll | kop.KwProtRed | kop.KwProtBlack |
				kop.KwPreventCombatDamageTo | kop.KwPreventCombatDamageFrom | kop.KwWither
			hasUnusual := false
			for kw := uint32(unusual); kw != 0; kw &= kw - 1 {
				f := 31 + bits.TrailingZeros32(kw)
				hasUnusual = hasUnusual || af[f] != 0 || bf[f] != 0
			}
			alreadyBlocked := false
			for t := 3; t <= v.NTok; t++ {
				i, f := v.tok(t)
				alreadyBlocked = alreadyBlocked || i[1] == ZBattlefield && f[14] != 0 && i[5] == o[2]
			}
			name := v.name(ai[0]) + "/" + v.name(bi[0])
			if !hasUnusual && !alreadyBlocked && (af[19] > rank || af[19] == rank && name < tie) {
				best, rank, tie = j, af[19], name
			}
		}
	}
	return best
}

func (v mistakeView) proposes(family, candidate, played int) bool {
	if candidate < 0 || v.sameMove(played, candidate) {
		return false
	}
	k := dirac.ActionKind(v.option(played)[0])
	switch family {
	case mistakeBurn:
		return true
	case mistakeAttack, mistakeBlock:
		return k == dirac.AkDone
	case mistakeDevelop:
		return k == dirac.AkPass
	case mistakeDelay:
		return v.nonHasteCast(played) != ""
	}
	return false
}

// nonHasteCast names a normal, hand-cast creature with no printed haste.
func (v mistakeView) nonHasteCast(j int) string {
	o := v.option(j)
	if dirac.ActionKind(o[0]) != dirac.AkCast || o[1] <= 2 || v.mode(j) != 0 {
		return ""
	}
	i, _ := v.tok(int(o[1]))
	if i[1] != ZHand || !v.creature(i[0]) {
		return ""
	}
	haste := 34 + bits.TrailingZeros32(uint32(kop.KwHaste))
	if v.cards.CardF[int(i[0]-1)*CardNF+haste] != 0 {
		return ""
	}
	return v.name(i[0])
}

// delayedCast is the second step. Stop on new hand information or a newly
// shown opposing card. Moving a known opposing card between public zones is
// allowed. The ended combat's visible result can still affect the legal menu.
func (v mistakeView) delayedCast(p *mistakePosition) int {
	if p.DelayedCard == "" || int(math.Round(float64(v.GloF[10]*7))) != p.HandSize[1] {
		return -1
	}
	hand, public := map[string]int{}, map[string]int{}
	for _, t := range p.Tokens {
		if t.Zone == ZHand {
			hand[t.Name]++
		}
		if mistakePublicOpponent(t.Name, t.Zone, t.Controller, t.IsToken) {
			public[t.Name]++
		}
	}
	for t := 1; t <= v.NTok; t++ {
		i, f := v.tok(t)
		name := v.name(i[0])
		if i[1] == ZHand {
			hand[name]--
		}
		if mistakePublicOpponent(name, i[1], i[2], f[17] != 0) {
			public[name]--
		}
	}
	for _, n := range hand {
		if n != 0 {
			return -1
		}
	}
	for _, n := range public {
		if n < 0 {
			return -1
		}
	}
	for j := 0; j < v.NOpt; j++ {
		if v.nonHasteCast(j) == p.DelayedCard {
			return j
		}
	}
	return -1
}

func mistakePublicOpponent(name string, zone, controller int32, token bool) bool {
	return name != "" && !token && controller == 1 &&
		(zone == ZBattlefield || zone == ZGraveyard || zone == ZExile || zone == ZStack)
}

type mistakeToken struct {
	Token                                      int
	Name                                       string
	Zone, Controller                           int32
	Power, Toughness, Damage                   int
	Tapped, Attacking, Blocking, Sick, IsToken bool
	BlockTarget, AttachedTo                    int32
	Keywords                                   uint32
}

type mistakeOption struct {
	Kind                    int32
	Mode                    float32
	Ability, Source, Target int32
}

type mistakePosition struct {
	Step, Turn, Seat         int
	Phase                    kop.Step
	Kind                     dirac.DecisionKind
	Choice                   int32
	Life                     [2]int
	HandSize                 [2]int
	Casting                  string
	DelayedCard              string `json:",omitempty"`
	VisibleHash, PrefixHash  string
	Played, Alternative      int
	Favourite                [2]int
	Probability              [2][]float64
	SampledOffFavourite      bool
	FavouritesDiffer         bool
	SharedConfidentFavourite bool
	Tokens                   []mistakeToken
	Options                  []mistakeOption
}

func (v mistakeView) position(sl *slot, h, prefix uint64, played, alternative int, ent, other *evalEntry) mistakePosition {
	p := mistakePosition{
		Step: sl.steps, Turn: v.turn(), Seat: int(sl.d.Player), Phase: v.phase(), Kind: v.kind(), Choice: v.GloI[1],
		Life:     [2]int{int(math.Round(float64(v.GloF[13] * 20))), int(math.Round(float64(v.GloF[14] * 20)))},
		HandSize: [2]int{int(math.Round(float64(v.GloF[9] * 7))), int(math.Round(float64(v.GloF[10] * 7)))},
		Casting:  v.name(v.GloI[3]), VisibleHash: fmt.Sprintf("%016x", h), PrefixHash: fmt.Sprintf("%016x", prefix),
		Played: played, Alternative: alternative,
	}
	for m, entry := range []*evalEntry{ent, other} {
		logits := entry.logits[:entry.n]
		fav := policyIndex(logits, true, sl)
		pr := make([]float64, len(logits))
		var sum float64
		for j := range logits {
			pr[j] = math.Exp(float64(logits[j] - logits[fav]))
			sum += pr[j]
		}
		for j := range pr {
			pr[j] /= sum
		}
		p.Favourite[m], p.Probability[m] = fav, pr
	}
	p.SampledOffFavourite = !v.sameMove(played, p.Favourite[0])
	p.FavouritesDiffer = !v.sameMove(p.Favourite[0], p.Favourite[1])
	p.SharedConfidentFavourite = !p.FavouritesDiffer &&
		p.Probability[0][p.Favourite[0]] >= .9 && p.Probability[1][p.Favourite[1]] >= .9
	for j := 0; j < v.NOpt; j++ {
		o := v.option(j)
		p.Options = append(p.Options, mistakeOption{o[0], v.mode(j), o[3], o[1], o[2]})
	}
	for t := 1; t <= v.NTok; t++ {
		i, f := v.tok(t)
		obj := mistakeToken{
			Token: t, Name: v.name(i[0]), Zone: i[1], Controller: i[2],
			Power: int(math.Round(float64(f[19] * 5))), Toughness: int(math.Round(float64(f[20] * 5))),
			Damage: int(math.Round(float64(f[18] * 5))), Tapped: f[12] != 0, Attacking: f[13] != 0,
			Blocking: f[14] != 0, Sick: f[15] != 0, BlockTarget: i[5], AttachedTo: i[4],
		}
		for k, kw := range f[31:63] {
			if kw != 0 {
				obj.Keywords |= 1 << k
			}
		}
		obj.IsToken = f[17] != 0
		p.Tokens = append(p.Tokens, obj)
	}
	return p
}

type mistakeEnd struct {
	Code, Winner, Turns, Decisions, Stall int
	OptionTrunc, TokenTrunc               int64
	Trajectory                            string
}

type mistakeBranch struct {
	End                    mistakeEnd
	Changes                int
	BurstStackPreviousStep bool `json:",omitempty"`
}

type mistakeCounts struct {
	Eligible, Proposed, OffFavourite, DifferentFavourite, SharedConfident int
}

type mistakeDealResult struct {
	DelayPlan       *mistakeBranch `json:",omitempty"`
	Deal, Focal     int
	Baseline        mistakeEnd
	DecisionKinds   [2][16]int
	Forced          [2]int
	BySeat          [2][mistakeFamilies]mistakeCounts
	Probes          [2][mistakeFamilies]*mistakePosition
	Alternatives    [2][mistakeFamilies]*mistakeBranch
	DevelopmentPlan *mistakeBranch    `json:",omitempty"`
	Integrity       *mistakeIntegrity `json:",omitempty"`
}

type mistakeIntegrity struct {
	Noop, Repeat, Reference            bool
	Hidden, RealBranches, OpeningMenus int
}

type mistakeInput struct {
	Config Config
	Rules  []string
	Smoke  bool
}

type mistakeRun struct {
	*Env
	deal                        Deal
	sl                          *slot
	fork                        dirac.Rollout
	hiddenChecks, openingChecks int
}

func (r *mistakeRun) view() mistakeView {
	b := r.b
	return mistakeView{Row{int(b.NTok[0]), int(b.NOpt[0]), b.TokF, b.TokI, b.GloF, b.GloI, b.OptI, b.OptF}, r.Cards}
}

// Alter private hands and library identities in a fork. Compare the full model
// row and legal menu in ordinary priority, combat and target windows without
// reveals. The fork never supplies an action or a result to the experiment.
func (r *mistakeRun) checkHidden(h uint64) error {
	sl := r.sl
	opp := 1 - sl.d.Player
	var before, after [256]dirac.CardID
	n := sl.s.HiddenCards(opp, before[:])
	if n < 2 {
		return nil
	}
	pool := before
	world := r.fork.Fork(&sl.s)
	rng := dirac.NewRand(r.deal.Seed, uint64(sl.steps+1))
	world.DealHidden(opp, &rng, pool[:n])
	world.HiddenCards(opp, after[:])
	if before == after {
		return nil
	}
	world.RedealOwnLibrary(sl.d.Player, &rng)
	var d dirac.Decision
	world.StepInto(&d)
	if d.Player != sl.d.Player || d.Kind != sl.d.Kind || d.Sub != sl.d.Sub ||
		!slices.Equal(d.Options[:d.N], sl.d.Options[:sl.d.N]) {
		return fmt.Errorf("hidden swap changed legal menu at decision %d", sl.steps)
	}
	var counts Stats
	beforeIDs := slices.Clone(r.b.TokI[:int(r.b.NTok[0])*TokNI])
	beforeF := slices.Clone(r.b.TokF[:int(r.b.NTok[0])*TokNF])
	r.encodeAt(sl, world, &d, 0, &counts)
	if r.rowHash(0) != h {
		changed := []string{}
		for t, obj := range sl.tokObj {
			id := t * TokNI
			f := t * TokNF
			if id < len(beforeIDs) && (!slices.Equal(beforeIDs[id:id+TokNI], r.b.TokI[id:id+TokNI]) ||
				!slices.Equal(beforeF[f:f+TokNF], r.b.TokF[f:f+TokNF])) {
				changed = append(changed, fmt.Sprintf("token=%d zone=%d object=%d private=%v identityChanged=%v",
					t+1, r.b.TokI[id+1], obj, obj >= 0 && world.Hidden(dirac.Obj(obj), sl.d.Player), beforeIDs[id] != r.b.TokI[id]))
			}
		}
		return fmt.Errorf("hidden swap changed observation at decision %d: %v", sl.steps, changed)
	}
	r.hiddenChecks++
	return nil
}

func (r *mistakeRun) walk(trace *mistakeDealResult, family int, probe *mistakePosition, repeatRule, noop, smoke bool) (mistakeBranch, error) {
	sl := r.sl
	var decks [dirac.MaxSeats][]dirac.CardID
	decks[0], decks[1] = sl.m.ids[0], sl.m.ids[1]
	sl.s.InitN(sl.m.tbl, decks, 2, r.deal.Seed, r.dcfg)
	sl.starter, sl.startPl, sl.rng = sl.s.ActivePlayer(), sl.s.StartingPlayer(), splitmix(r.deal.Seed^0x5851F42D4C957F2D)
	sl.sst = Stats{}
	out := mistakeBranch{}
	seen, delayFinished := false, false
	prefix := uint64(0x85ebca6b)
	burstStack := false
	for sl.steps = 0; ; sl.steps++ {
		if family == mistakeBurn && seen && !noop && int(sl.s.Turn()) == probe.Turn {
			// Observe the stack also between elided passes. Such passes do
			// not get policy draws or affect the diagnostic's decision count.
			for {
				burstStack = r.burstIsOnStack(probe.Seat)
				sl.s.StepOne(&sl.d)
				if !sl.s.Elides(&sl.d) {
					break
				}
				sl.s.Elide(&sl.d)
			}
		} else {
			burstStack = false
			sl.s.StepInto(&sl.d)
		}
		if sl.d.Kind == dirac.DkNone || sl.steps >= r.cfg.MaxDecisions {
			over, win := sl.s.Terminal()
			code := EndDraw
			switch {
			case sl.d.Kind != dirac.DkNone:
				code = EndTruncated
			case over && win >= 0:
				code = EndNatural
			}
			out.End = mistakeEnd{code, int(win), int(sl.s.Turn()), sl.steps, int(sl.s.StallReason()),
				sl.sst.OptTrunc, sl.sst.TokTrunc, fmt.Sprintf("%016x", prefix)}
			if probe != nil && !seen {
				return out, fmt.Errorf("replay ended before intervention %d", probe.Step)
			}
			out.BurstStackPreviousStep = burstStack && code == EndNatural && probe != nil &&
				int(win) == probe.Seat && sl.s.Life(1-probe.Seat) <= 0 && int(sl.s.Turn()) == probe.Turn
			return out, nil
		}
		m := int(sl.seatModel(sl.d.Player))
		ev := sl.mseat[m].ev
		optTrunc, tokTrunc := sl.sst.OptTrunc, sl.sst.TokTrunc
		ent := ev.ask(&sl.s, &sl.d)
		if ent.n < 1 {
			return out, fmt.Errorf("empty encoded legal menu at decision %d", sl.steps)
		}
		h := r.rowHash(0)
		played := policyIndex(ent.logits[:ent.n], false, sl) // always consume the ordinary draw
		chosen := played
		v := r.view()
		seat := int(sl.d.Player)
		truncated := sl.sst.OptTrunc != optTrunc || sl.sst.TokTrunc != tokTrunc
		if smoke && !truncated {
			opening := v.turn() == 1 && v.kind() == dirac.DkPriority && v.GloF[8] == 0
			for j := 0; j < v.NOpt && opening; j++ {
				k := dirac.ActionKind(v.option(j)[0])
				opening = k == dirac.AkPass || k == dirac.AkPlayLand
			}
			if opening {
				for t := 1; t <= v.NTok; t++ {
					i, _ := v.tok(t)
					if i[1] == ZOffered {
						return out, fmt.Errorf("a first-turn land menu unexpectedly offers a hidden card")
					}
				}
				r.openingChecks++
			}
			ordinary := v.kind() == dirac.DkPriority && v.GloF[8] == 0 || v.kind() == dirac.DkBlockers ||
				v.kind() == dirac.DkAttackers || v.kind() == dirac.DkTarget
			if ordinary && (opening || sl.steps%29 == 11) {
				if err := r.checkHidden(h); err != nil {
					return out, err
				}
			}
		}
		if trace != nil {
			if sl.d.N == 1 {
				trace.Forced[seat]++
			} else {
				trace.DecisionKinds[seat][sl.d.Kind]++
			}
			if ent.n > 1 && !truncated {
				for f := range mistakeNames {
					alt := v.candidate(f)
					if alt < 0 {
						continue
					}
					c := &trace.BySeat[seat][f]
					c.Eligible++
					if !v.proposes(f, alt, played) {
						continue
					}
					c.Proposed++
					second := sl.mseat[1-m].ev.ask(&sl.s, &sl.d)
					if r.rowHash(0) != h || second.n != ent.n {
						return out, fmt.Errorf("same-position model comparison changed the input")
					}
					p := v.position(sl, h, prefix, played, alt, ent, second)
					if f == mistakeDelay {
						p.DelayedCard = v.nonHasteCast(played)
					}
					if p.SampledOffFavourite {
						c.OffFavourite++
					}
					if p.FavouritesDiffer {
						c.DifferentFavourite++
					}
					if p.SharedConfidentFavourite {
						c.SharedConfident++
					}
					if trace.Probes[seat][f] == nil {
						trace.Probes[seat][f] = &p
					}
				}
			}
		}
		if probe != nil && sl.steps == probe.Step {
			if seat != probe.Seat || fmt.Sprintf("%016x", h) != probe.VisibleHash ||
				fmt.Sprintf("%016x", prefix) != probe.PrefixHash || played != probe.Played ||
				truncated || int(ent.n) <= probe.Alternative ||
				v.candidate(family) != probe.Alternative || !v.proposes(family, probe.Alternative, played) {
				return out, fmt.Errorf("replay prefix or alternate disagrees at decision %d", sl.steps)
			}
			seen = true
			if !noop {
				chosen = probe.Alternative
			}
		} else if repeatRule && seen && out.Changes < 4 && seat == probe.Seat && v.turn() == probe.Turn && !truncated {
			switch family {
			case mistakeDevelop:
				if alt := v.candidate(family); v.proposes(family, alt, played) {
					chosen = alt
				}
			case mistakeDelay:
				if !delayFinished && v.kind() == dirac.DkPriority && v.phase() == kop.StepMain2 && v.GloF[8] == 0 {
					delayFinished = true
					if alt := v.delayedCast(probe); alt >= 0 && !v.sameMove(alt, played) {
						chosen = alt
					}
				}
			}
		}
		if played != chosen {
			out.Changes++
		}
		prefix = splitmix(prefix ^ h ^ uint64(seat)<<56 ^ uint64(chosen)<<48)
		index := sl.optMap[chosen]
		if index < 0 || index >= int(sl.d.N) {
			return out, fmt.Errorf("illegal encoded choice at decision %d", sl.steps)
		}
		sl.s.Apply(sl.d.Options[index])
	}
}

func (r *mistakeRun) burstIsOnStack(seat int) bool {
	s := &r.sl.s
	s.Project(&r.sl.p)
	if r.sl.p.NStack == 0 {
		return false
	}
	top := r.sl.p.Stack[r.sl.p.NStack-1]
	return top.Kind == 0 && int(top.Ctrl) == seat &&
		top.Targets[0] == dirac.PlayerTarget0+dirac.TCode(1-seat) &&
		r.sl.m.tbl.CardName(top.Card) == "Burst Lightning"
}

func newMistakeRun(in mistakeInput) (*mistakeRun, error) {
	cfg := in.Config
	if len(cfg.GoNet) != 2 || len(cfg.Deals) == 0 || runtime.GOMAXPROCS(0) != 1 {
		return nil, fmt.Errorf("two frozen models, fixed deals and GOMAXPROCS=1 are required")
	}
	cfg.Workers, cfg.Batch, cfg.Mulligans, cfg.Opp = 1, 1, 2, OppSelf
	cfg.Tokens, cfg.Options, cfg.MaxDecisions = 96, 128, 4000
	cfg.Search, cfg.DealRng = true, true // raw model seats (zero simulations)
	e, err := New(cfg)
	if err != nil {
		return nil, err
	}
	// The functions below use only the ordinary encoder and Go evaluator's buffers.
	T, O := cfg.Tokens, cfg.Options
	b := &Buffers{
		TokF: make([]float32, T*TokNF), TokI: make([]int32, T*TokNI), NTok: make([]int32, 1),
		GloF: make([]float32, GloNF), GloI: make([]int32, GloNI),
		OptI: make([]int32, O*OptNI), OptF: make([]float32, O*OptNF), NOpt: make([]int32, 1),
		Seat: make([]int32, 1), Game: make([]int64, 1), Active: make([]int32, 1), Deal: make([]int32, 1),
		EndGame: make([]int64, 1), EndCode: make([]int32, 1), EndWinner: make([]int32, 1),
		EndSeat: make([]int32, 1), EndDeal: make([]int32, 1), EndTurns: make([]int32, 1),
	}
	if err := e.Bind(b); err != nil {
		return nil, err
	}
	if err := e.BindSearch(&SearchBuffers{Model: make([]int32, 1), Logits: make([]float32, O), Value: make([]float32, 1)}); err != nil {
		return nil, err
	}
	sl := e.slots[0]
	for i := range sl.mseat {
		sl.mseat[i] = e.newModelSeat(sl, 0, int32(i), 0)
	}
	return &mistakeRun{Env: e, sl: sl}, nil
}

// RunMistake122 reads an experiment manifest and emits one JSON row per deal.
// The separate private manifest contains deck indexes and seeds.
func RunMistake122(input io.Reader, output io.Writer) error {
	var in mistakeInput
	if err := json.NewDecoder(input).Decode(&in); err != nil {
		return err
	}
	r, err := newMistakeRun(in)
	if err != nil {
		return err
	}
	enc := json.NewEncoder(output)
	for i, d := range in.Config.Deals {
		result, err := r.dealResult(i, d, in)
		if err != nil {
			return fmt.Errorf("deal %d: %w", i, err)
		}
		if err := enc.Encode(result); err != nil {
			return err
		}
	}
	return nil
}

func (r *mistakeRun) dealResult(i int, d Deal, in mistakeInput) (mistakeDealResult, error) {
	row := mistakeDealResult{Deal: i, Focal: d.Learner}
	if d.Learner < 0 || d.Learner > 1 || d.A < 0 || d.B < 0 || d.A >= len(r.decks) || d.B >= len(r.decks) {
		return row, fmt.Errorf("malformed deal")
	}
	m, err := r.getMatchup([2]int{d.A, d.B})
	if err != nil {
		return row, err
	}
	defer r.putMatchup(m)
	r.deal, r.sl.m, r.sl.deal, r.sl.seatRep = d, m, i, d.Learner
	base, err := r.walk(&row, -1, nil, false, false, in.Smoke)
	if err != nil {
		return row, err
	}
	row.Baseline = base.End
	var first *mistakePosition
	var firstF, branches int
	for s := range row.Probes {
		for f, p := range row.Probes[s] {
			if p == nil || !slices.Contains(in.Rules, mistakeNames[f]) || len(in.Rules) < mistakeFamilies && s != d.Learner {
				continue
			}
			one, err := r.walk(nil, f, p, false, false, false)
			if err != nil || one.Changes != 1 {
				return row, fmt.Errorf("%s invalid one-change replay (%d): %v", mistakeNames[f], one.Changes, err)
			}
			row.Alternatives[s][f] = &one
			branches++
			if first == nil {
				first, firstF = p, f
			}
			if (f == mistakeDevelop || f == mistakeDelay) && s == d.Learner {
				plan, err := r.walk(nil, f, p, true, false, false)
				limit := 4
				if f == mistakeDelay {
					limit = 2
				}
				if err != nil || plan.Changes < 1 || plan.Changes > limit || plan.Changes == 1 && plan != one {
					return row, fmt.Errorf("invalid %s plan replay (%d): %v", mistakeNames[f], plan.Changes, err)
				}
				if f == mistakeDevelop {
					row.DevelopmentPlan = &plan
				} else {
					row.DelayPlan = &plan
				}
			}
		}
	}
	if in.Smoke {
		again, err := r.walk(nil, -1, nil, false, false, false)
		if err != nil || base != again {
			return row, fmt.Errorf("same deal did not repeat: %v", err)
		}
		row.Integrity = &mistakeIntegrity{Repeat: true, Hidden: r.hiddenChecks, RealBranches: branches,
			OpeningMenus: r.openingChecks}
		r.hiddenChecks, r.openingChecks = 0, 0
		if first != nil {
			if row.Alternatives[first.Seat][firstF].End.Trajectory == base.End.Trajectory {
				return row, fmt.Errorf("real change did not diverge")
			}
			noop, err := r.walk(nil, firstF, first, false, true, false)
			if err != nil || base != noop {
				return row, fmt.Errorf("no-op intervention did not repeat: %v", err)
			}
			row.Integrity.Noop = true
		}
		// Cross-check our unmodified game against the normal raw evaluator.
		r.cfg.Deals = []Deal{d}
		r.sl.m, r.sl.done = nil, false
		if err := r.SearchReset(); err != nil {
			return row, err
		}
		b := r.b
		if b.EndGame[0] < 0 || int(b.EndCode[0]) != base.End.Code ||
			int(b.EndTurns[0]) != base.End.Turns || r.sl.steps != base.End.Decisions ||
			base.End.Code == EndNatural && int(b.EndWinner[0]) != base.End.Winner {
			return row, fmt.Errorf("normal raw evaluator disagreed with baseline: %v", base.End)
		}
		for !r.sl.done {
			if err := r.SearchStep(); err != nil {
				return row, err
			}
		}
		r.putMatchup(r.sl.m)
		r.sl.m = nil
		row.Integrity.Reference = true
	}
	return row, nil
}

// mistake122OptionRefs decodes card and player pointers for the FDN
// diagnostic. In the kernel, zero is both a real object index and a
// placeholder in unused fields. Casting modes and trigger/pick ordinals
// are not entity pointers.
func mistake122OptionRefs(d *dirac.Decision, a dirac.Action) (src, tgt dirac.TCode) {
	src, tgt = dirac.NoTarget, dirac.NoTarget
	switch a.Kind() {
	case dirac.AkPass, dirac.AkDone, dirac.AkKeep, dirac.AkMulligan, dirac.AkMode:
	case dirac.AkTarget:
		tgt = a.Target()
	case dirac.AkAttack, dirac.AkBlock:
		src, tgt = a.Source(), a.Target()
	case dirac.AkActivate:
		src = a.Source()
		if a.Mode()&0x80 != 0 {
			tgt = a.Target()
		}
	case dirac.AkChoose:
		if mistake122ChoiceHasSource(d.Sub, a.Mode()) {
			src = a.Source()
		}
	default:
		src = a.Source()
	}
	return
}

// These FDN menus explicitly identify a card or permanent. Unknown and
// scalar choices have no encoded object. The engine menu itself is unchanged.
func mistake122ChoiceHasSource(kind dirac.ChoiceKind, mode uint8) bool {
	switch kind {
	case dirac.ChBottom, dirac.ChScry, dirac.ChSurveil, dirac.ChArrange,
		dirac.ChCostDiscard, dirac.ChCostSacrifice, dirac.ChCostTap, dirac.ChDiscard,
		dirac.ChSacrifice, dirac.ChLegend, dirac.ChDivide, dirac.ChCleanupDiscard,
		dirac.ChCostSubCtr, dirac.ChCostBlight, dirac.ChCommanderZone, dirac.ChVoteCard,
		dirac.ChDrawUpto, dirac.ChAsUnblocked, dirac.ChMoveCounterAny, dirac.ChMoveCounterKind,
		dirac.ChGenPayPick, dirac.ChGenSearch, dirac.ChGenDig, dirac.ChGenPileSplit,
		dirac.ChGenChooseEach, dirac.ChGenCastFree, dirac.ChGenChooseCard,
		dirac.ChGenDivide, dirac.ChGenLeyline, dirac.ChGenHiddenPick, dirac.ChGenHandMove,
		dirac.ChGenResTarget, dirac.ChGenReplOrder, dirac.ChGenEnchant, dirac.ChCastDivide,
		dirac.ChCostExile, dirac.ChGenPayReturn, dirac.ChCostReturn, dirac.ChGenClone,
		dirac.ChGenReveal, dirac.ChGenTapOrUntap, dirac.ChGenExplore, dirac.ChGenBolster,
		dirac.ChGenProlif, dirac.ChGenConvoke, dirac.ChGenManifestDread, dirac.ChGenPayTap,
		dirac.ChGenCasualty, dirac.ChGenPayExile, dirac.ChGenImprint, dirac.ChGenClash,
		dirac.ChGenKeepTapped, dirac.ChGenCopyPick, dirac.ChGenRingBearer, dirac.ChRoomDoor:
		return true
	case dirac.ChGenPeekReveal, dirac.ChBand, dirac.ChEnlist, dirac.ChExert,
		dirac.ChGenTokCopy, dirac.ChCostForage:
		return mode != 0
	}
	return false
}

// An explicitly named card in a hidden zone is emitted only for a menu
// that shows that card to its chooser. Ordinary cast, target, combat and
// priority options cannot reveal an unrelated hand or library card.
func mistake122OfferIsShown(d *dirac.Decision, a dirac.Action, o *dirac.ProjObj) bool {
	if a.Kind() != dirac.AkChoose {
		return false
	}
	switch o.Zone {
	case kop.ZoneLibrary:
		switch d.Sub {
		case dirac.ChScry, dirac.ChSurveil, dirac.ChArrange, dirac.ChGenSearch, dirac.ChGenDig,
			dirac.ChGenPeekReveal, dirac.ChGenExplore, dirac.ChGenManifestDread, dirac.ChGenClash,
			dirac.ChGenCastFree, dirac.ChGenPileSplit:
			return true
		}
	case kop.ZoneHand:
		switch d.Sub {
		case dirac.ChDiscard, dirac.ChGenSearch, dirac.ChGenReveal, dirac.ChGenHandMove:
			return true
		}
	case kop.ZoneExile:
		// A face-down card in someone else's exile stays unnamed even when
		// its object is a legal choice.
		return false
	default:
		// A public command zone or a chooser's sideboard can be offered.
		return o.Zone == kop.ZoneCommand || o.Zone == kop.ZoneSideboard && o.Owner == d.Player
	}
	return false
}
