package organic

// Exp 277 probe B (hist277.go): does the game's public history tell a player what the opponent holds?
//
// With Config.HistLog set, every game slot keeps an event ring per seat built only from moves both players see (what
// was cast and when, priority passes with lands untapped, lands left untapped at the end of a turn, land drops,
// attacks, blocks, hand sizes at turn starts). At a keyed share HistP (default 0.2) of decisions in turns
// HistTurns [lo, hi] (default 4-12) it appends one JSON line: public snapshot features of the decider's position,
// the opponent's history features, the dealer's prior from the closed-list decks (OppBelief), and, as training-only
// labels that no model ever reads, whether the opponent's hand holds an instant-speed card (an instant, flash, or a
// self-flash card) and one it could cast with its untapped lands (mana value <= untapped lands). Play is unchanged
// (the log only reads the state); off: bit-identical.

import (
	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// HistRec is one logged decision.
type HistRec struct {
	Deal   int                `json:"deal"`
	Game   int64              `json:"game"`
	Step   int                `json:"step"`
	Seat   int                `json:"seat"`
	Snap   map[string]float64 `json:"snap"`
	Hist   map[string]float64 `json:"hist"`
	Prior  map[string]float64 `json:"prior"`
	Label  map[string]float64 `json:"label"`
	Kind   int                `json:"dkind"`
	TurnNo int                `json:"turn"`
}

// histSeat is one player's public event ring, summarised as running counts.
type histSeat struct {
	casts, instCasts, mainCasts       int // spells cast; at instant timing (not their own empty-stack main phase)
	instLastTurn, castLastOwnTurn     int // instant-timing casts in the last completed turn; casts in their last own turn
	passOpen, passOpenThisTurn        int // priority passes in the other player's turn with >= 2 untapped lands
	eotOpenSum, eotOpenN, eotOpenLast int // untapped lands left at the end of their own turns
	lands, turnsNoLand, ownTurns      int
	landThisTurn                      bool
	attacks, attacksLast, blocks      int
	handAtOwnStart, handPrevStart     int
	lastCastTurn                      int
	curInst, curCast                  int // this turn's counters (rolled at the turn change)
}

type histSlot struct {
	seat [2]histSeat
	turn int
	act  uint8
}

// histPrior: per untapped-land count L (0..10), the closed-list decks' mean share of instant-speed cards (and of
// those with mana value <= L); the prior for a hand of h cards is mean over decks of 1 - (1 - f)^h.
type histPrior struct {
	inst []float64   // per deck: instant-speed share
	cast [][]float64 // per deck, per L
}

const histMaxL = 10

func instantSpeed(t *kop.Table, c dirac.CardID) bool {
	if int(c) < 0 || int(c) >= len(t.Cards) {
		return false
	}
	cd := &t.Cards[c]
	return cd.Types&kop.TLand == 0 && (cd.Types&kop.TInstant != 0 || cd.Keywords&kop.KwFlash != 0 || cd.SelfFlash)
}

func histPriorOf(t *kop.Table, bel [][]kop.CardID) *histPrior {
	hp := &histPrior{}
	for _, d := range bel {
		if len(d) == 0 {
			continue
		}
		var n float64
		var cast [histMaxL + 1]float64
		for _, c := range d {
			if !instantSpeed(t, c) {
				continue
			}
			n++
			mv := t.Cards[c].Cost.MV()
			for l := mv; l <= histMaxL; l++ {
				if l >= 0 {
					cast[l]++
				}
			}
		}
		hp.inst = append(hp.inst, n/float64(len(d)))
		row := make([]float64, histMaxL+1)
		for l := range row {
			row[l] = cast[l] / float64(len(d))
		}
		hp.cast = append(hp.cast, row)
	}
	return hp
}

func (hp *histPrior) prior(hand, untapped int) (inst, cast float64) {
	if hp == nil || len(hp.inst) == 0 {
		return -1, -1
	}
	l := min(max(untapped, 0), histMaxL)
	for k := range hp.inst {
		inst += 1 - pow(1-hp.inst[k], hand)
		cast += 1 - pow(1-hp.cast[k][l], hand)
	}
	n := float64(len(hp.inst))
	return inst / n, cast / n
}

func pow(x float64, n int) float64 {
	r := 1.0
	for ; n > 0; n-- {
		r *= x
	}
	return r
}

// boardCounts: p's lands, untapped lands and creatures on the battlefield (public).
func boardCounts(s *dirac.State, p uint8) (lands, untapped, creatures int) {
	t := s.Table()
	for o := 0; o < s.NumObjs(); o++ {
		ob := dirac.Obj(o)
		if s.ObjZone(ob) != kop.ZoneBattlefield || s.Controller(ob) != p {
			continue
		}
		c := s.ObjCard(ob)
		if int(c) >= 0 && int(c) < len(t.Cards) && t.Cards[c].Types&kop.TLand != 0 {
			lands++
			if !s.Tapped(ob) {
				untapped++
			}
		}
		if s.IsCreature(ob) {
			creatures++
		}
	}
	return
}

func isCast(k dirac.ActionKind) bool {
	switch k {
	case dirac.AkCast, dirac.AkCastCasualty, dirac.AkSneak, dirac.AkBestow, dirac.AkWebSling, dirac.AkMayFlash,
		dirac.AkCastConspire, dirac.AkMutate:
		return true
	}
	return false
}

func sorceryWindow(s *dirac.State, p uint8) bool {
	st := s.StepNow()
	return s.ActivePlayer() == p && (st == kop.StepMain1 || st == kop.StepMain2) && s.StackLen() == 0
}

func (h *histSlot) reset(s *dirac.State) {
	*h = histSlot{turn: s.Turn(), act: s.ActivePlayer()}
	for p := range h.seat {
		h.seat[p].handAtOwnStart = s.HandSize(uint8(p))
		h.seat[p].handPrevStart = h.seat[p].handAtOwnStart
	}
}

// roll closes the previous turn when the turn number moves: end-of-turn untapped lands of the player whose turn
// ended, turn counters, the new active player's hand size at its start.
func (h *histSlot) roll(s *dirac.State) {
	if s.Turn() == h.turn {
		return
	}
	prev := &h.seat[h.act]
	_, unt, _ := boardCounts(s, h.act) // the next player's untap step does not untap the previous player's lands
	prev.eotOpenSum += unt
	prev.eotOpenN++
	prev.eotOpenLast = unt
	prev.ownTurns++
	if !prev.landThisTurn {
		prev.turnsNoLand++
	}
	prev.castLastOwnTurn = prev.curCast
	for p := range h.seat {
		q := &h.seat[p]
		q.instLastTurn, q.curInst = q.curInst, 0
		q.passOpenThisTurn = 0
	}
	prev.curCast, prev.landThisTurn = 0, false
	h.turn, h.act = s.Turn(), s.ActivePlayer()
	nw := &h.seat[h.act]
	nw.handPrevStart, nw.handAtOwnStart = nw.handAtOwnStart, s.HandSize(h.act)
	nw.attacksLast = 0
}

// note records move a of the deciding player (public: every move is seen by both players).
func (h *histSlot) note(s *dirac.State, p uint8, a dirac.Action) {
	q := &h.seat[p]
	k := a.Kind()
	switch {
	case isCast(k):
		q.casts++
		q.curCast++
		q.lastCastTurn = s.Turn()
		if sorceryWindow(s, p) {
			q.mainCasts++
		} else {
			q.instCasts++
			q.curInst++
		}
	case k == dirac.AkPass:
		if s.ActivePlayer() != p {
			if _, unt, _ := boardCounts(s, p); unt >= 2 {
				q.passOpen++
				q.passOpenThisTurn++
			}
		}
	case k == dirac.AkPlayLand:
		q.lands++
		q.landThisTurn = true
	case k == dirac.AkAttack:
		q.attacks++
		q.attacksLast++
	case k == dirac.AkBlock:
		q.blocks++
	}
}

// histFeatures: the decider me's public snapshot and the opponent's history features. Reads only public state
// (counts, the battlefield, life, sizes) and the ring.
func (h *histSlot) features(s *dirac.State, d *dirac.Decision, me uint8) (snap, hist map[string]float64, oppUnt int) {
	op := 1 - me
	ml, mu, mc := boardCounts(s, me)
	ol, ou, oc := boardCounts(s, op)
	b2 := func(x bool) float64 {
		if x {
			return 1
		}
		return 0
	}
	st := s.StepNow()
	snap = map[string]float64{
		"turn": float64(s.Turn()), "my_turn": b2(s.ActivePlayer() == me), "step": float64(st),
		"combat": b2(st > kop.StepMain1 && st < kop.StepMain2), "end_step": b2(st >= kop.StepEnd),
		"my_life": float64(s.LifeOf(me)), "opp_life": float64(s.LifeOf(op)),
		"opp_hand": float64(s.HandSize(op)), "my_hand": float64(s.HandSize(me)),
		"opp_lands": float64(ol), "opp_untapped": float64(ou), "my_lands": float64(ml), "my_untapped": float64(mu),
		"opp_creatures": float64(oc), "my_creatures": float64(mc), "opp_library": float64(s.LibrarySize(op)),
		"stack": float64(s.StackLen()), "dkind": float64(d.Kind),
	}
	q := &h.seat[op]
	eotMean := -1.0
	if q.eotOpenN > 0 {
		eotMean = float64(q.eotOpenSum) / float64(q.eotOpenN)
	}
	since := float64(s.Turn() - q.lastCastTurn)
	if q.casts == 0 {
		since = float64(s.Turn())
	}
	hist = map[string]float64{
		"casts": float64(q.casts), "inst_casts": float64(q.instCasts), "main_casts": float64(q.mainCasts),
		"inst_casts_last_turn": float64(q.instLastTurn), "inst_casts_this_turn": float64(q.curInst),
		"casts_last_own_turn": float64(q.castLastOwnTurn), "pass_open": float64(q.passOpen),
		"pass_open_this_turn": float64(q.passOpenThisTurn), "eot_open_mean": eotMean,
		"eot_open_last": float64(q.eotOpenLast), "land_drops": float64(q.lands),
		"turns_no_land": float64(q.turnsNoLand), "own_turns": float64(q.ownTurns), "attacks": float64(q.attacks),
		"attacks_last": float64(q.attacksLast), "blocks": float64(q.blocks),
		"hand_own_start": float64(q.handAtOwnStart), "hand_prev_start": float64(q.handPrevStart),
		"hand_delta": float64(s.HandSize(op) - q.handAtOwnStart), "turns_since_cast": since,
	}
	return snap, hist, ou
}

// histLabels: training-only. Reads the opponent's hidden hand.
func histLabels(s *dirac.State, op uint8, untapped int) map[string]float64 {
	t := s.Table()
	var inst, cast float64
	for _, o := range s.HandObjs(op) {
		c := s.ObjCard(o)
		if instantSpeed(t, c) {
			inst = 1
			if t.Cards[c].Cost.MV() <= untapped {
				cast = 1
			}
		}
	}
	return map[string]float64{"instant": inst, "castable": cast}
}

// histSwapProbe (tests only): called with each logged row's features, to re-derive them after the opponent's hidden
// cards are re-dealt (they must not change).
var histSwapProbe func(sl *slot, me uint8, snap, hist map[string]float64)

// histNewGame starts the slot's rings for a new game.
func (e *Env) histNewGame(sl *slot) {
	if sl.hist277 == nil {
		sl.hist277 = &histSlot{}
	}
	sl.hist277.reset(&sl.s)
}

// histNote: before move a is applied (sl.d is its decision). Logs the decision at the keyed share, then records a.
func (e *Env) histNote(sl *slot, a dirac.Action) {
	h := sl.hist277
	s := &sl.s
	h.roll(s)
	me := sl.d.Player
	lo, hi := 4, 12
	if len(e.cfg.HistTurns) == 2 {
		lo, hi = e.cfg.HistTurns[0], e.cfg.HistTurns[1]
	}
	p := e.cfg.HistP
	if p <= 0 {
		p = 0.2
	}
	if t := s.Turn(); t >= lo && t <= hi && sl.d.N >= 1 {
		r := splitmix(sl.gameSeed ^ uint64(sl.steps+1)*0xA0761D6478BD642F ^ 0x68697374)
		if float64(r>>11)/(1<<53) < p {
			snap, hist, ou := h.features(s, &sl.d, me)
			if histSwapProbe != nil {
				histSwapProbe(sl, me, snap, hist)
			}
			pi, pc := sl.m.histPrior.prior(s.HandSize(1-me), ou)
			e.hist277.write(&HistRec{Deal: sl.deal, Game: sl.game, Step: sl.steps, Seat: int(me), Snap: snap,
				Hist: hist, Prior: map[string]float64{"instant": pi, "castable": pc},
				Label: histLabels(s, 1-me, ou), Kind: int(sl.d.Kind), TurnNo: s.Turn()})
			sl.sst.HistRows++
		}
	}
	h.note(s, me, a)
}
