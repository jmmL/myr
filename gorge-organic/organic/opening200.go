package organic

// Opening rules from the network's own numbers (exp 200): mulligans and bottoming learned from self-play only.
//
//   - Deal.HandSeed (replicate deals): the learner seat's first seven, their order and who plays first are fixed by
//     HandSeed and the learner's deck alone; the opponent's deck, both libraries' order and every later random number
//     come from the deal's Seed. Two deals with the same HandSeed and learner deck are the same opening with
//     different luck.
//   - Config.OpenVecs logs, with Config.OpenLog, the network's pooled position vector (the [summary, token mean]
//     input its value head reads, 2·D floats) and the final-layer vector of every own hand card (D floats each) at
//     the learner's first keep-or-redraw decision; and, on BottomChoice 1 deals, for every distinct card the redrawn
//     hand could put back, the network's probability for it and its value and vectors of the six-card position that
//     results.
//   - Config.OpenTurns logs the learner seat's model value at its first decision in its own turns 2, 3 and 4.
//   - Config.OpenRule / Config.BottomRule (per model id, a JSON file; "" none) decide that model's first
//     keep-or-redraw and its first mulligan's card to put back from the network's own outputs and vectors only:
//     kind "value-threshold" (redraw when the hand's value is below Play / Draw), "afterstate-value" (bottoming: put
//     back the card whose resulting position the network values highest) or "set-model" (a small learned model on the
//     vectors). The seat's raw choice is drawn first in every case (the slot's random stream is unchanged), so a deal
//     whose opening the rule leaves alone plays exactly as without it under DealRng.
//
// Everything here reads only the deciding seat's redacted view, as the network does.

import (
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"os"
	"slices"

	"github.com/adams-shaun/gorge/dirac"
)

// Rule kinds (OpenRule.Kind).
const (
	RuleValueThreshold = "value-threshold"
	RuleAfterstate     = "afterstate-value"
	RuleSetModel       = "set-model"
)

// OpenRule is an exp 200 opening or bottoming rule (organic/fit_200.py writes it).
type OpenRule struct {
	Kind string `json:"kind"`
	// value-threshold: redraw when the network's value of the first seven is below Play (on the play) / Draw.
	Play float32 `json:"play"`
	Draw float32 `json:"draw"`
	// set-model: phi(card) = relu(CardW·((v-CardMean)/CardStd)+CardB), H1 wide, summed over the hand; the context
	// x = [sum phi (H1), pooled (2D), on the play (1), possible-hands block (PossNF, when Poss > 0)] is standardised
	// with CtxMean/CtxStd, then out = W2·relu(W1·x+B1)+B2. Opening: redraw when out > Threshold. Bottoming: put back
	// the card whose resulting position has the highest out.
	CardIn   int       `json:"card_in"`
	H1       int       `json:"h1"`
	H2       int       `json:"h2"`
	CardMean []float32 `json:"card_mean"`
	CardStd  []float32 `json:"card_std"`
	CardW    []float32 `json:"card_w"` // [H1][CardIn] row-major
	CardB    []float32 `json:"card_b"`
	CtxMean  []float32 `json:"ctx_mean"`
	CtxStd   []float32 `json:"ctx_std"`
	W1       []float32 `json:"w1"` // [H2][ctx] row-major
	B1       []float32 `json:"b1"`
	W2       []float32 `json:"w2"` // [H2]
	B2       float32   `json:"b2"`
	Poss     int       `json:"poss"` // other hands for the possible-hands block (0: none)
	// Threshold: opening set-model redraws when its output is above it.
	Threshold float32 `json:"threshold"`
}

// LoadOpenRule reads and checks a rule file. bottom: the rule decides bottoming (afterstate kinds allowed).
func LoadOpenRule(path string, bottom bool) (*OpenRule, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	r := &OpenRule{}
	if err = json.Unmarshal(raw, r); err != nil {
		return nil, fmt.Errorf("organic: rule %s: %w", path, err)
	}
	switch r.Kind {
	case RuleValueThreshold:
		if bottom {
			return nil, errors.New("organic: rule " + path + ": value-threshold is an opening rule")
		}
	case RuleAfterstate:
		if !bottom {
			return nil, errors.New("organic: rule " + path + ": afterstate-value is a bottoming rule")
		}
	case RuleSetModel:
		ctx := r.H1 + 1 + r.ctxPooled()
		if r.Poss > 0 {
			ctx += PossNF
		}
		if r.CardIn <= 0 || r.H1 <= 0 || r.H2 <= 0 || len(r.CardMean) != r.CardIn || len(r.CardStd) != r.CardIn ||
			len(r.CardW) != r.H1*r.CardIn || len(r.CardB) != r.H1 || len(r.CtxMean) < r.H1+1 ||
			len(r.CtxMean) != len(r.CtxStd) || len(r.W1) != r.H2*len(r.CtxMean) || len(r.B1) != r.H2 ||
			len(r.W2) != r.H2 || len(r.CtxMean) != ctx {
			return nil, fmt.Errorf("organic: rule %s: set-model shapes", path)
		}
		if bottom && r.Poss > 0 {
			return nil, errors.New("organic: rule " + path + ": a bottoming set-model has no possible-hands block")
		}
	default:
		return nil, fmt.Errorf("organic: rule %s: unknown kind %q", path, r.Kind)
	}
	return r, nil
}

// ctxPooled is the pooled vector's length the set-model was fitted with (stored implicitly: ctx minus the rest).
func (r *OpenRule) ctxPooled() int {
	n := len(r.CtxMean) - r.H1 - 1
	if r.Poss > 0 {
		n -= PossNF
	}
	return n
}

// predict is the set-model's output for a position's hand-card vectors, pooled vector, play flag and block.
func (r *OpenRule) predict(cards [][]float32, pooled []float32, onPlay bool, poss []float32) float32 {
	x := make([]float32, len(r.CtxMean))
	h := make([]float32, r.H1)
	for _, v := range cards {
		for o := 0; o < r.H1; o++ {
			s := r.CardB[o]
			w := r.CardW[o*r.CardIn : (o+1)*r.CardIn]
			for j := 0; j < r.CardIn && j < len(v); j++ {
				s += w[j] * (v[j] - r.CardMean[j]) / r.CardStd[j]
			}
			if s > 0 {
				h[o] += s
			}
		}
	}
	copy(x, h)
	np := r.ctxPooled()
	copy(x[r.H1:r.H1+np], pooled)
	if onPlay {
		x[r.H1+np] = 1
	}
	if r.Poss > 0 {
		copy(x[r.H1+np+1:], poss)
	}
	for j := range x {
		x[j] = (x[j] - r.CtxMean[j]) / r.CtxStd[j]
	}
	out := r.B2
	nx := len(x)
	for o := 0; o < r.H2; o++ {
		s := r.B1[o]
		w := r.W1[o*nx : (o+1)*nx]
		for j, v := range x {
			s += w[j] * v
		}
		if s > 0 {
			out += r.W2[o] * s
		}
	}
	return out
}

// posVectors encodes s at d for z's seat and returns the network's value there, its pooled position vector and the
// pool card and final-layer vector of every own hand card (token order). It needs z's model in Go. The slot's row
// is left encoding s at d.
func (z *modelSeat) posVectors(sl *slot, s *dirac.State, d *dirac.Decision) (float32, []float32, []int32, [][]float32) {
	e := sl.e
	ent := z.ev.ask(s, d)
	m := int(z.ev.model)
	if m >= len(e.gonets) || e.gonets[m] == nil {
		panic("organic: exp 200 vectors need the seat's model in Go (go_net)")
	}
	n := e.gonets[m]
	if sl.vecSc == nil {
		sl.vecSc = new(GoScratch)
	}
	sc := sl.vecSc
	T, O, i := e.cfg.Tokens, e.cfg.Options, z.ev.i
	b := e.b
	ntok := int(b.NTok[i])
	ti := b.TokI[i*T*TokNI : (i+1)*T*TokNI]
	// the Go path: the vectors below are read from its scratch (the C forward keeps them in its own buffer)
	v := n.ForwardDeckGo(sc, b.TokF[i*T*TokNF:(i+1)*T*TokNF], ti, ntok, b.GloF[i*GloNF:(i+1)*GloNF],
		b.GloI[i*GloNI:(i+1)*GloNI], b.OptI[i*O*OptNI:(i+1)*O*OptNI], b.OptF[i*O*OptNF:(i+1)*O*OptNF], 0,
		b.DeckI[i*DeckK:(i+1)*DeckK], b.DeckN[i*DeckK:(i+1)*DeckK], nil)
	if math.Abs(float64(v-ent.value)) > 1e-4 {
		panic(fmt.Sprintf("organic: exp 200 vector pass value %v, network answer %v", v, ent.value))
	}
	D := n.D
	pooled := append([]float32(nil), sc.oIn[:2*D]...)
	var cards []int32
	var vecs [][]float32
	for k := 0; k < ntok; k++ {
		t := ti[k*TokNI : (k+1)*TokNI]
		if t[1] == ZHand && t[2] == 0 {
			cards = append(cards, t[0]-1)
			vecs = append(vecs, append([]float32(nil), sc.h[(k+1)*D:(k+2)*D]...))
		}
	}
	return ent.value, pooled, cards, vecs
}

// afterBottom is the six-card position after s's ChBottom decision d puts back option opt, encoded for the same
// seat (the decision with its options cleared). Returns the value, pooled vector and hand vectors there; the slot's
// row is restored to s at d.
func (z *modelSeat) afterBottom(sl *slot, s *dirac.State, d *dirac.Decision, opt dirac.Action) (float32, []float32, []int32, [][]float32) {
	if sl.ruleSt == nil {
		sl.ruleSt = new(dirac.State)
	}
	w := sl.ruleSt
	w.CopyFrom(s)
	var wd dirac.Decision
	w.StepInto(&wd)
	w.Apply(opt)
	dd := *d
	dd.N = 0
	v, pooled, cards, vecs := z.posVectors(sl, w, &dd)
	z.ev.ask(s, d) // leave the slot's row encoding the real position
	return v, pooled, cards, vecs
}

// optionProbs is the network's probability for each of d's options at s (softmax over the encoded options; an option
// the encoding dropped gets 0). The row is left encoding s at d.
func (z *modelSeat) optionProbs(sl *slot, s *dirac.State, d *dirac.Decision) []float32 {
	ent := z.ev.ask(s, d)
	n := int(ent.n)
	out := make([]float32, d.N)
	if n == 0 {
		return out
	}
	mx := ent.logits[0]
	for j := 1; j < n; j++ {
		mx = max(mx, ent.logits[j])
	}
	var sum float64
	for j := 0; j < n; j++ {
		sum += math.Exp(float64(ent.logits[j] - mx))
	}
	for j := 0; j < n && j < len(sl.optMap); j++ {
		out[sl.optMap[j]] = float32(math.Exp(float64(ent.logits[j]-mx)) / sum)
	}
	return out
}

// ruleRedraw applies an opening rule to seat p's first seven (value val at the decision).
func (z *modelSeat) ruleRedraw(sl *slot, r *OpenRule, p uint8, val float32) bool {
	s, d := &sl.s, &sl.d
	onPlay := s.StartingPlayer() == p
	switch r.Kind {
	case RuleValueThreshold:
		if onPlay {
			return val < r.Play
		}
		return val < r.Draw
	case RuleSetModel:
		v, pooled, _, vecs := z.posVectors(sl, s, d)
		var poss []float32
		if r.Poss > 0 {
			poss = z.possible(sl, p, v, sl.handPool(p), r.Poss)
		}
		return r.predict(vecs, pooled, onPlay, poss) > r.Threshold
	}
	return false
}

// ruleBottom applies a bottoming rule: the index into cands of the card to put back.
func (z *modelSeat) ruleBottom(sl *slot, r *OpenRule, p uint8, cands []bottomCand) int {
	s, d := &sl.s, &sl.d
	onPlay := s.StartingPlayer() == p
	best, bestScore := 0, float32(0)
	for i, bc := range cands {
		v, pooled, _, vecs := z.afterBottom(sl, s, d, d.Options[bc.optIdx])
		sc := v
		if r.Kind == RuleSetModel {
			sc = r.predict(vecs, pooled, onPlay, nil)
		}
		if i == 0 || sc > bestScore {
			best, bestScore = i, sc
		}
	}
	return best
}

// logBottomCands fills the opening record's per-candidate network numbers (Config.OpenVecs, BottomChoice 1 deals).
func (z *modelSeat) logBottomCands(sl *slot, cands []bottomCand) {
	s, d := &sl.s, &sl.d
	probs := z.optionProbs(sl, s, d)
	r := sl.orec
	r.BottomP = make([]float32, len(cands))
	r.BottomAV = make([]float32, len(cands))
	r.BottomVec = make([][]float32, len(cands))
	r.BottomHandCards = make([][]int32, len(cands))
	r.BottomHandVec = make([][][]float32, len(cands))
	for i, bc := range cands {
		r.BottomP[i] = probs[bc.optIdx]
		r.BottomAV[i], r.BottomVec[i], r.BottomHandCards[i], r.BottomHandVec[i] = z.afterBottom(sl, s, d, d.Options[bc.optIdx])
	}
}

// turnValue logs (Config.OpenTurns) the learner seat's value at its first decision in its own turns 2, 3 and 4.
func (z *modelSeat) turnValue(sl *slot) {
	s, d := &sl.s, &sl.d
	p := d.Player
	if sl.orec == nil || int(p) != sl.seatRep || s.ActivePlayer() != p || s.Turn() < 2 {
		return
	}
	t := s.Turn()
	own := t / 2
	if s.StartingPlayer() == p {
		own = (t + 1) / 2
	}
	if own < 2 || own > 4 {
		return
	}
	r := sl.orec
	if r.TurnV == nil {
		r.TurnV = []float32{TurnUnseen, TurnUnseen, TurnUnseen}
	}
	if r.TurnV[own-2] == TurnUnseen {
		r.TurnV[own-2] = z.ev.ask(s, d).value
	}
}

// TurnUnseen marks an OpenRec.TurnV entry whose turn the game never reached (with a decision of the seat's).
const TurnUnseen = 9

// sevenFrom is the first seven (in hand order) a game dealt from seed gives seat p with its deck in both seats.
func (e *Env) sevenFrom(sl *slot, p uint8, seed uint64) (want []dirac.CardID, onPlay bool) {
	if sl.handSt == nil {
		sl.handSt = new(dirac.State)
	}
	ps := sl.handSt
	var pd [dirac.MaxSeats][]dirac.CardID
	pd[0], pd[1] = sl.m.ids[p], sl.m.ids[p]
	ps.InitN(sl.m.tbl, pd, 2, seed, e.dcfg)
	var buf [2 * dirac.MaxDeck]dirac.CardID
	ps.HiddenCards(p, buf[:])
	return append([]dirac.CardID(nil), buf[:ps.HandSize(p)]...), ps.StartingPlayer() == p
}

// dealWanted re-deals seat p's hidden cards so its hand holds want (in order) and its library the rest, shuffled by
// a stream from salt.
func dealWanted(s *dirac.State, p uint8, want []dirac.CardID, a, b uint64) {
	var buf [2 * dirac.MaxDeck]dirac.CardID
	n := s.HiddenCards(p, buf[:])
	if s.HandSize(p) != len(want) {
		panic("organic: exp 200: the seat's hand size is not the wanted hand's")
	}
	rest := append([]dirac.CardID(nil), buf[:n]...)
	for _, c := range want {
		j := slices.Index(rest, c)
		if j < 0 {
			panic("organic: exp 200: the wanted hand is not in the seat's hidden cards")
		}
		rest = slices.Delete(rest, j, j+1)
	}
	r := dirac.NewRand(a, b)
	r.ShuffleCards(rest)
	s.DealHiddenOrdered(p, append(append([]dirac.CardID(nil), want...), rest...))
}

// fixRedraw (Deal.RedrawSeed) re-deals the learner's hidden cards at its first mulligan's bottoming so its seven are
// those RedrawSeed deals from its deck alone, then re-poses the decision.
func (e *Env) fixRedraw(sl *slot, p uint8) {
	want, _ := e.sevenFrom(sl, p, sl.redrawSeed)
	sl.redrawSeed = 0
	dealWanted(&sl.s, p, want, sl.gameSeed, 0x201)
	sl.s.StepInto(&sl.d)
}

// fixHand (Deal.HandSeed) gives the learner seat p the first seven and the play or draw that HandSeed deals from its
// deck alone, keeping everything else from the deal's seed. It may restart the game from a derived seed until the
// play or draw matches (about two tries). Returns the seed the game was finally dealt from.
func (e *Env) fixHand(sl *slot, m *matchup, decks [dirac.MaxSeats][]dirac.CardID, p uint8, seed, handSeed uint64) uint64 {
	sl.m = m
	want, wantPlay := e.sevenFrom(sl, p, handSeed)
	for tries := 0; (sl.s.StartingPlayer() == p) != wantPlay; tries++ {
		if tries > 200 {
			panic("organic: exp 200 hand seed: no deal seed gives the wanted play or draw")
		}
		seed = splitmix(seed + 0x200)
		sl.s.InitN(m.tbl, decks, 2, seed, e.gameConfig(sl))
	}
	dealWanted(&sl.s, p, want, seed, 0x200)
	return seed
}
