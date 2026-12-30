package organic

// Opening hands (exp 090): a seat's first keep-or-redraw decision, in search mode.
//
//   - Deal.Open forces the deal's learner seat's opening for paired label games: OpenKeep keeps the first seven;
//     OpenRedraw takes one London mulligan and keeps the second hand. The model puts the card back (raw), as always.
//   - Config.OpenLog records, for every fixed deal with a learner seat, that seat's first mulligan decision: its
//     OpenFeatures, the hand, play or draw, the model's value there, the mulligans taken and the cards put back.
//     Read with Env.OpenLog between steps.
//   - Config.OpenNet (per model id) is a small learned opening model. At that model's seat's first mulligan decision
//     it predicts the score gained by redrawing instead of keeping, from OpenFeatures alone, and redraws when the
//     prediction is above the file's threshold; otherwise the seat's own choice stands. The seat's raw choice is drawn
//     first in every case, so the slot's random stream is the same as without OpenNet: with Config.DealRng a deal
//     whose opening is unchanged plays out exactly as it would without OpenNet.
//   - Config.DealRng restarts a fixed deal's slot random stream from the deal's seed, so a deal plays the same way
//     whichever slot takes it (and both legs of a paired label start from the same stream).
//
// OpenFeatures use only what the deciding player knows: its own hand, its own deck list (unordered), whether it is
// on the play, and its own model's value of its redacted view. Nothing about the opponent's cards.

import (
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"os"
	"slices"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// Deal.Open values.
const (
	OpenFree   = 0 // the seat decides
	OpenKeep   = 1 // keep the first seven
	OpenRedraw = 2 // one London mulligan, then keep
)

// OpenNF is the length of OpenFeatures:
//
//	[0:80]    hand card facts summed (CardNF)
//	[80:160]  own deck card facts averaged and scaled to seven cards (CardNF)
//	[160]     on the play (s.StartingPlayer() == p)
//	[161]     model's value at the decision (tanh, for the deciding seat)
//	[162:170] exact hand land count one-hot (0..7)
//	[170:176] hand lands producing each mana color W,U,B,R,G,C (from AbF mana bits)
//	[176]     hand lands entering tapped (ReplEntersTapped)
//	[177]     hand fetch/search lands (land with no mana ability + activated ability)
//	[178:184] own deck lands producing W,U,B,R,G,C (scaled to 7 cards)
//	[184]     non-land mana sources in hand
//	[185]     own deck lands entering tapped (scaled to 7 cards)
//	[186:192] hand non-land CMC histogram (<=1, 2, 3, 4, 5, 6+)
//	[192:196] hand creature CMC histogram (<=2, 3, 4, 5+)
//	[196:202] own deck non-land CMC histogram (<=1, 2, 3, 4, 5, 6+, scaled to 7 cards)
//	[202:207] hand non-land cards requiring >=1 pip of W,U,B,R,G
//	[207]     hand non-land cards missing a required color from direct hand lands
//	[208]     hand non-land cards still missing a required color even with hand fetch lands
//	[209]     hand non-land cards whose colors are all met (incl. fetch lands)
//	[210:214] color-met hand non-land cards castable at CMC<=2&<=lands, CMC<=3&<=lands, CMC<=lands, CMC<=lands+1
//	[214]     min CMC among hand non-land cards / 8 (1.0 if none)
//	[215]     min CMC among color-met hand non-land cards / 8 (1.0 if none)
//	[216]     hand non-land cards requiring >=2 pips of a color with <2 hand sources (incl. fetch)
//	[217]     distinct WUBRG colors producible by hand lands (incl. fetch up to deck basic colors)
const OpenNF = 2*CardNF + 58

// PossNF is the length of the possible-hands block (exp 144, Config.OpenPossible) appended to OpenFeatures for an
// opening model fitted with it (its file's nf is OpenNF+PossNF):
//
//	[0] the hand's percentile among PossK other seven-card hands dealt from the seat's own deck (share of them the
//	    seat's model values lower, ties half)
//	[1] those hands' mean model value; [2] their standard deviation
//	[3] the hand's model value minus that mean
//	[4] their lower quartile; [5] their upper quartile
//
// The other hands come from the seat's own hidden cards at its first mulligan (its whole deck: hand + library), each
// dealt into a copy of the position and valued by the seat's own model from its redacted view. They use a random
// stream seeded from the hand itself, so the slot's stream is untouched and both legs of a paired label see the same
// block. Nothing about the opponent's cards.
const PossNF = 6

// PossK is the default number of other hands (Config.OpenPossible 0 with a fitted net that needs the block).
const PossK = 32

// BottomNF is the length of BottomFeatures (exp 117): OpenFeatures(H' \ {c_j}) + CardF[c_j] + manaProd[c_j](6) +
// tapped(1) + isFetchLand(1) = 218 + 80 + 8 = 306.
const BottomNF = OpenNF + CardNF + 8

// OpenRec is one logged opening (Config.OpenLog).
type OpenRec struct {
	Deal        int         `json:"deal"`
	Game        int64       `json:"game"`
	Seat        int         `json:"seat"`
	OnPlay      bool        `json:"on_play"`
	Open        int         `json:"open"`                   // the deal's Open
	Hand        []int32     `json:"hand"`                   // pool card ids of the first seven
	Value       float32     `json:"value"`                  // the seat's model value at the decision (tanh)
	F           []float32   `json:"f"`                      // OpenFeatures
	Mulls       int         `json:"mulls"`                  // mulligans taken (cards put back)
	Bottom      []int32     `json:"bottom"`                 // pool card ids put back, in order
	NetMull     bool        `json:"net_mull"`               // the seat's OpenNet chose to redraw
	BottomHand  []int32     `json:"bottom_hand,omitempty"`  // 7-card redrawn hand (logged when BottomChoice == 1)
	BottomCands []int32     `json:"bottom_cands,omitempty"` // unique candidate pool card ids (BottomChoice == 1)
	BottomF     [][]float32 `json:"bottom_f,omitempty"`     // BottomFeatures per unique candidate (BottomChoice == 1)
	// exp 200 (opening200.go). Config.OpenVecs: the network's pooled vector and own hand cards' vectors at the first
	// keep-or-redraw; per bottoming candidate (BottomChoice == 1): its probability, and the value, pooled vector and
	// hand vectors of the six-card position after putting it back. Config.OpenTurns: the seat's value at its own
	// turns 2, 3, 4 (TurnUnseen: not reached). RuleMull / RuleBottom: an OpenRule redrew / a BottomRule chose.
	Vec             []float32     `json:"vec,omitempty"`
	HandCards       []int32       `json:"hand_cards,omitempty"`
	HandVec         [][]float32   `json:"hand_vec,omitempty"`
	BottomP         []float32     `json:"bottom_p,omitempty"`
	BottomAV        []float32     `json:"bottom_av,omitempty"`
	BottomVec       [][]float32   `json:"bottom_vec,omitempty"`
	BottomHandCards [][]int32     `json:"bottom_hand_cards,omitempty"`
	BottomHandVec   [][][]float32 `json:"bottom_hand_vec,omitempty"`
	TurnV           []float32     `json:"turn_v,omitempty"`
	RuleMull        bool          `json:"rule_mull,omitempty"`
	RuleBottom      bool          `json:"rule_bottom,omitempty"`
	done            bool          // the game has ended (OpenLog returns only these)
}

// OpenNet is a small learned opening model: standardised features, ReLU hidden layers, one linear output (the
// predicted score of redrawing minus keeping).
type OpenNet struct {
	NF        int         `json:"nf"`
	Mean      []float32   `json:"mean"`
	Std       []float32   `json:"std"`
	W         [][]float32 `json:"w"` // per layer, row-major [out][in]
	B         [][]float32 `json:"b"`
	Out       []int       `json:"out"` // per layer, output width
	Threshold float32     `json:"threshold"`
}

// LoadOpenNet reads an opening model (organic/open_fit.py writes it): OpenNF features, or OpenNF+PossNF with the
// possible-hands block (exp 144).
func LoadOpenNet(path string) (*OpenNet, error) {
	n, err := loadMLPNet(path, OpenNF+PossNF)
	if err == nil {
		return n, nil
	}
	return loadMLPNet(path, OpenNF)
}

// LoadBottomNet reads a learned bottoming model (organic/bottom_fit.py writes it).
func LoadBottomNet(path string) (*OpenNet, error) {
	return loadMLPNet(path, BottomNF)
}

func loadMLPNet(path string, expectedNF int) (*OpenNet, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	n := &OpenNet{}
	if err = json.Unmarshal(raw, n); err != nil {
		return nil, fmt.Errorf("organic: mlp net %s: %w", path, err)
	}
	if n.NF != expectedNF || len(n.Mean) != expectedNF || len(n.Std) != expectedNF || len(n.W) == 0 || len(n.W) != len(n.B) ||
		len(n.W) != len(n.Out) {
		return nil, fmt.Errorf("organic: mlp net %s: wants %d features and matching layers", path, expectedNF)
	}
	in := expectedNF
	for l := range n.W {
		if len(n.W[l]) != n.Out[l]*in || len(n.B[l]) != n.Out[l] {
			return nil, fmt.Errorf("organic: mlp net %s: layer %d shape", path, l)
		}
		in = n.Out[l]
	}
	if in != 1 {
		return nil, errors.New("organic: mlp net " + path + ": last layer must have one output")
	}
	return n, nil
}

// Predict returns the model's scalar output for features f.
func (n *OpenNet) Predict(f []float32) float32 {
	x := make([]float32, n.NF)
	for j := range x {
		x[j] = (f[j] - n.Mean[j]) / n.Std[j]
	}
	for l := range n.W {
		out := n.Out[l]
		y := make([]float32, out)
		in := len(x)
		for o := 0; o < out; o++ {
			s := n.B[l][o]
			w := n.W[l][o*in : (o+1)*in]
			for j, v := range x {
				s += w[j] * v
			}
			if l < len(n.W)-1 && s < 0 {
				s = 0
			}
			y[o] = s
		}
		x = y
	}
	return x[0]
}

// cardManaStats reads a pool card's mana production, ETB-tapped flag, and activated-ability flag from CardTables.
func (ct *CardTables) cardManaStats(c int32) (prod [6]bool, anyMana, tapped, activated bool) {
	abBase := int(c) * MaxAb
	for a := 0; a < MaxAb; a++ {
		ai := ct.AbI[(abBase+a)*AbNI : (abBase+a+1)*AbNI]
		if ai[0] == 0 {
			break
		}
		if ai[0] == int32(kop.AbActivated)+1 {
			activated = true
		}
		if ai[3] == int32(kop.ReplEntersTapped)+1 {
			tapped = true
		}
		af := ct.AbF[(abBase+a)*AbNF : (abBase+a+1)*AbNF]
		for m := 0; m < 6; m++ {
			if af[96+m] > 0 {
				prod[m] = true
				anyMana = true
			}
		}
	}
	return
}

func cmcBin6(cmc int) int {
	if cmc <= 1 {
		return 0
	}
	if cmc >= 6 {
		return 5
	}
	return cmc - 1
}

// openFeatures describes seat p's opening from p's side only: hand facts, own deck facts, true play/draw,
// a5's value, land-count one-hot, land mana production (WUBRGC), tapped/fetch lands, hand & deck CMC curves,
// and pure-rules color-match/castability counts. Nothing about the opponent's cards or library order.
func (e *Env) openFeatures(sl *slot, p uint8, onPlay bool, value float32, hand []int32) []float32 {
	f := make([]float32, OpenNF)
	ct := e.Cards
	cf := ct.CardF

	// Hand CardF sum + land/curve/mana-production facts.
	var handLands int
	var handProd [6]int
	var handFetch int
	for _, c := range hand {
		if c < 0 {
			continue
		}
		cRow := cf[int(c)*CardNF : int(c+1)*CardNF]
		for j, v := range cRow {
			f[j] += v
		}
		prod, anyMana, tapped, activated := ct.cardManaStats(c)
		if cRow[0] > 0 { // Land
			handLands++
			for m := 0; m < 6; m++ {
				if prod[m] {
					handProd[m]++
				}
			}
			if tapped {
				f[176]++
			}
			if !anyMana && activated {
				handFetch++
				f[177]++
			}
		} else {
			if anyMana {
				f[184]++
			}
			cmc := int(cRow[30]*8 + 0.5)
			f[186+cmcBin6(cmc)]++
			if cRow[1] > 0 { // Creature
				cb := cmc - 2
				if cb < 0 {
					cb = 0
				} else if cb > 3 {
					cb = 3
				}
				f[192+cb]++
			}
		}
	}

	// Own deck CardF avg*7 + deck land mana production + deck tapped lands + deck CMC curve + deck basic colors.
	var deckBasicColors [5]bool
	// The seat's own list: the matchup's ids, or for an arena game (whose host brings the table, so the matchup has no
	// ids: exp 192) the cards the seat owns, which before the first draw is its whole deck. Its own cards only.
	var deck []kop.CardID
	if int(p) < len(sl.m.ids) {
		deck = sl.m.ids[p]
	} else {
		var buf [2 * dirac.MaxDeck]dirac.CardID
		deck = buf[:sl.s.OwnedCards(p, buf[:])]
	}
	if len(deck) > 0 {
		w := float32(7) / float32(len(deck))
		for _, id := range deck {
			if c := sl.m.poolOf[id]; c >= 0 {
				cRow := cf[int(c)*CardNF : int(c+1)*CardNF]
				for j, v := range cRow {
					f[CardNF+j] += w * v
				}
				prod, _, tapped, _ := ct.cardManaStats(c)
				if cRow[0] > 0 { // Land
					for m := 0; m < 6; m++ {
						if prod[m] {
							f[178+m] += w
						}
					}
					if tapped {
						f[185] += w
					}
					if cRow[11] > 0 { // Basic land
						for m := 0; m < 5; m++ {
							if prod[m] {
								deckBasicColors[m] = true
							}
						}
					}
				} else {
					cmc := int(cRow[30]*8 + 0.5)
					f[196+cmcBin6(cmc)] += w
				}
			}
		}
	}

	if onPlay {
		f[2*CardNF] = 1
	}
	f[2*CardNF+1] = value

	// Exact hand land count one-hot [162:170] and hand mana production [170:176].
	lc := handLands
	if lc > 7 {
		lc = 7
	}
	f[162+lc] = 1
	for m := 0; m < 6; m++ {
		f[170+m] = float32(handProd[m])
	}

	// Color-match & castability facts (pure rules facts from card pips vs hand lands + fetch lands).
	minSpellCMC, minCastCMC := 8, 8
	hasSpell, hasCast := false, false
	for _, c := range hand {
		if c < 0 {
			continue
		}
		cRow := cf[int(c)*CardNF : int(c+1)*CardNF]
		if cRow[0] > 0 {
			continue
		}
		cmc := int(cRow[30]*8 + 0.5)
		if !hasSpell || cmc < minSpellCMC {
			minSpellCMC, hasSpell = cmc, true
		}
		missingDirect := 0
		missingUnfixable := 0
		missingFixable := 0
		doubleUnmet := false
		for m := 0; m < 5; m++ {
			pips := int(cRow[23+m]*3 + 0.5)
			if pips <= 0 {
				continue
			}
			f[202+m]++
			if handProd[m] == 0 {
				missingDirect++
				if deckBasicColors[m] {
					missingFixable++
				} else {
					missingUnfixable++
				}
			}
			if pips >= 2 {
				avail := handProd[m]
				if deckBasicColors[m] {
					avail += handFetch
				}
				if avail < 2 {
					doubleUnmet = true
				}
			}
		}
		if missingDirect > 0 {
			f[207]++
		}
		metWithFetch := missingUnfixable == 0 && missingFixable <= handFetch
		if !metWithFetch {
			f[208]++
		} else {
			f[209]++
			if cmc <= 2 && cmc <= handLands {
				f[210]++
			}
			if cmc <= 3 && cmc <= handLands {
				f[211]++
			}
			if cmc <= handLands {
				f[212]++
			}
			if cmc <= handLands+1 {
				f[213]++
			}
			if !hasCast || cmc < minCastCMC {
				minCastCMC, hasCast = cmc, true
			}
		}
		if doubleUnmet {
			f[216]++
		}
	}
	if hasSpell {
		f[214] = float32(minSpellCMC) / 8
	} else {
		f[214] = 1
	}
	if hasCast {
		f[215] = float32(minCastCMC) / 8
	} else {
		f[215] = 1
	}
	directColors, extraBasicColors := 0, 0
	for m := 0; m < 5; m++ {
		if handProd[m] > 0 {
			directColors++
		} else if deckBasicColors[m] {
			extraBasicColors++
		}
	}
	f[217] = float32(directColors + min(handFetch, extraBasicColors))
	return f
}

// handPool lists seat p's hand as pool card ids (-1: a card outside the pool).
func (sl *slot) handPool(p uint8) []int32 {
	objs := sl.s.FeatZoneList(p, kop.ZoneHand, nil)
	out := make([]int32, 0, len(objs))
	for _, o := range objs {
		out = append(out, sl.m.poolOf[sl.s.ObjCard(o)])
	}
	return out
}

// bottomFeatures describes the 6-card hand remaining after putting card hand7[candIdx] on the bottom,
// concatenated with the removed card's 80 CardF facts and 8 mana/tapped/fetch bits (306 floats total).
// Pure rules facts from seat p's own view; zero opponent info.
func (e *Env) bottomFeatures(sl *slot, p uint8, onPlay bool, value float32, hand7 []int32, candIdx int) []float32 {
	hand6 := make([]int32, 0, len(hand7)-1)
	for i, c := range hand7 {
		if i != candIdx {
			hand6 = append(hand6, c)
		}
	}
	f := make([]float32, BottomNF)
	copy(f[:OpenNF], e.openFeatures(sl, p, onPlay, value, hand6))
	c := hand7[candIdx]
	if c >= 0 {
		ct := e.Cards
		cRow := ct.CardF[int(c)*CardNF : int(c+1)*CardNF]
		copy(f[OpenNF:OpenNF+CardNF], cRow)
		prod, anyMana, tapped, activated := ct.cardManaStats(c)
		for m := 0; m < 6; m++ {
			if prod[m] {
				f[OpenNF+CardNF+m] = 1
			}
		}
		if tapped {
			f[OpenNF+CardNF+6] = 1
		}
		if cRow[0] > 0 && !anyMana && activated {
			f[OpenNF+CardNF+7] = 1
		}
	}
	return f
}

type bottomCand struct {
	optIdx  int
	handIdx int
	card    int32
}

// uniqueBottomCands returns one candidate per distinct pool card id in hand7, matched to d.Options.
func uniqueBottomCands(sl *slot, p uint8, hand7 []int32) []bottomCand {
	s, d := &sl.s, &sl.d
	seen := make(map[int32]bool, len(hand7))
	handUsed := make([]bool, len(hand7))
	var out []bottomCand
	for k, opt := range d.Options[:d.N] {
		c := int32(-1)
		if o := dirac.Obj(opt.Source()); s.ObjOwner(o) == p {
			c = sl.m.poolOf[s.ObjCard(o)]
		}
		if seen[c] {
			continue
		}
		seen[c] = true
		hIdx := -1
		for i, hc := range hand7 {
			if !handUsed[i] && hc == c {
				hIdx = i
				handUsed[i] = true
				break
			}
		}
		if hIdx < 0 {
			continue
		}
		out = append(out, bottomCand{optIdx: k, handIdx: hIdx, card: c})
	}
	return out
}

// opening handles z's mulligan and bottoming decisions under Deal.Open, Deal.BottomChoice, Config.OpenLog,
// Config.OpenNet and Config.BottomNet. False: none applies and the seat decides as before.
func (z *modelSeat) opening(sl *slot) (dirac.Action, bool) {
	e, s, d := sl.e, &sl.s, &sl.d
	p := d.Player
	mine := sl.seatRep >= 0 && int(p) == sl.seatRep
	if d.Kind == dirac.DkChoose && d.Sub == dirac.ChBottom {
		firstMull := s.Mulligans(p) == 1
		if mine && firstMull && sl.redrawSeed != 0 {
			e.fixRedraw(sl, p) // exp 200 stage A: the redrawn seven fixed across luck replicates
		}
		var bnet *OpenNet
		if m := int(z.ev.model); m < len(e.bottomnets) && firstMull {
			bnet = e.bottomnets[m]
		}
		var brule *OpenRule
		if m := int(z.ev.model); m < len(e.bottomrules) && firstMull {
			brule = e.bottomrules[m]
		}
		forcedBottom := mine && sl.bottomChoice > 0 && firstMull
		logBottom := mine && sl.orec != nil
		if !forcedBottom && bnet == nil && brule == nil && !logBottom {
			return 0, false
		}
		a := z.raw(sl) // drawn in every case for DealRng parity
		if (forcedBottom || bnet != nil || brule != nil) && d.N > 0 {
			hand7 := sl.handPool(p)
			cands := uniqueBottomCands(sl, p, hand7)
			if len(cands) > 0 {
				onPlay := s.StartingPlayer() == p
				val := z.ev.ask(s, d).value
				if forcedBottom {
					if logBottom && sl.bottomChoice == 1 {
						sl.orec.BottomHand = hand7
						sl.orec.BottomCands = make([]int32, len(cands))
						sl.orec.BottomF = make([][]float32, len(cands))
						for i, bc := range cands {
							sl.orec.BottomCands[i] = bc.card
							sl.orec.BottomF[i] = e.bottomFeatures(sl, p, onPlay, val, hand7, bc.handIdx)
						}
						if e.cfg.OpenVecs {
							z.logBottomCands(sl, cands)
						}
					}
					idx := sl.bottomChoice - 1
					if idx >= len(cands) {
						idx = len(cands) - 1
					}
					a = d.Options[cands[idx].optIdx]
				} else if brule != nil {
					sl.sst.BottomDec++
					a = d.Options[cands[z.ruleBottom(sl, brule, p, cands)].optIdx]
					if logBottom {
						sl.orec.RuleBottom = true
					}
				} else if bnet != nil {
					sl.sst.BottomDec++
					bestIdx := 0
					var bestScore float32
					for i, bc := range cands {
						sc := bnet.Predict(e.bottomFeatures(sl, p, onPlay, val, hand7, bc.handIdx))
						if i == 0 || sc > bestScore {
							bestScore = sc
							bestIdx = i
						}
					}
					a = d.Options[cands[bestIdx].optIdx]
				}
			}
		}
		if logBottom {
			c := int32(-1)
			if o := dirac.Obj(a.Source()); s.ObjOwner(o) == p {
				c = sl.m.poolOf[s.ObjCard(o)]
			}
			sl.orec.Bottom = append(sl.orec.Bottom, c)
			sl.orec.Mulls = s.Mulligans(p)
		}
		return a, true
	}
	if d.Kind != dirac.DkMulligan {
		return 0, false
	}
	first := s.Mulligans(p) == 0
	var net *OpenNet
	if m := int(z.ev.model); m < len(e.opennets) {
		net = e.opennets[m]
	}
	var rule *OpenRule
	if m := int(z.ev.model); m < len(e.openrules) {
		rule = e.openrules[m]
	}
	logIt := mine && first && e.cfg.OpenLog && sl.deal >= 0
	forced := mine && sl.open != OpenFree
	if !forced && !logIt && (net == nil && rule == nil || !first) {
		return 0, false
	}
	keep, mull := -1, -1
	for k, o := range d.Options[:d.N] {
		switch o.Kind() {
		case dirac.AkKeep:
			keep = k
		case dirac.AkMulligan:
			mull = k
		}
	}
	var f []float32
	if logIt || net != nil && first {
		hand := sl.handPool(p)
		onPlay := s.StartingPlayer() == p
		val := z.ev.ask(s, d).value
		f = e.openFeatures(sl, p, onPlay, val, hand)
		if k := e.possK(net); k > 0 {
			f = append(f, z.possible(sl, p, val, hand, k)...)
		}
		if logIt {
			sl.orec = &OpenRec{Deal: sl.deal, Game: sl.game, Seat: int(p), OnPlay: onPlay, Open: sl.open,
				Hand: hand, Value: f[2*CardNF+1], F: f}
			if e.cfg.OpenVecs {
				_, sl.orec.Vec, sl.orec.HandCards, sl.orec.HandVec = z.posVectors(sl, s, d)
			}
			e.mu.Lock()
			e.openLog = append(e.openLog, sl.orec)
			e.mu.Unlock()
		}
	}
	if forced {
		switch {
		case sl.open == OpenRedraw && first && mull >= 0:
			return d.Options[mull], true
		case keep >= 0:
			return d.Options[keep], true
		}
	}
	if rule != nil && first {
		a := z.raw(sl) // drawn in every case: the same random stream as without the rule
		sl.sst.OpenDec++
		if mull >= 0 && z.ruleRedraw(sl, rule, p, z.ev.ask(s, d).value) {
			sl.sst.OpenMull++
			if sl.orec != nil && logIt {
				sl.orec.RuleMull = true
			}
			z.ev.ask(s, d)
			return d.Options[mull], true
		}
		z.ev.ask(s, d)
		return a, true
	}
	if net != nil && first {
		a := z.raw(sl) // drawn in every case: the same random stream as without the net
		sl.sst.OpenDec++
		if mull >= 0 && net.Predict(f) > net.Threshold {
			sl.sst.OpenMull++
			if sl.orec != nil && logIt {
				sl.orec.NetMull = true
			}
			return d.Options[mull], true
		}
		return a, true
	}
	return 0, false
}

// possK is the number of other hands for the possible-hands block: Config.OpenPossible, or PossK when the seat's
// opening model was fitted with the block; 0: no block.
func (e *Env) possK(net *OpenNet) int {
	if e.cfg.OpenPossible > 0 {
		return e.cfg.OpenPossible
	}
	if net != nil && net.NF == OpenNF+PossNF {
		return PossK
	}
	return 0
}

// possible is the possible-hands block (PossNF) for seat p's first seven, valued val by its model: k other hands from
// its own deck, each dealt into a copy of the position and valued by the same model.
func (z *modelSeat) possible(sl *slot, p uint8, val float32, hand []int32, k int) []float32 {
	s, d := &sl.s, &sl.d
	var buf [2 * dirac.MaxDeck]dirac.CardID
	n := s.HiddenCards(p, buf[:])
	// exp 200: start from the cards in pool order, not hand-then-library order, so the block depends on the seat's
	// own deck and hand only (not on its library's hidden order, which differs between replicate deals).
	slices.SortStableFunc(buf[:n], func(x, y dirac.CardID) int { return int(sl.m.poolOf[x]) - int(sl.m.poolOf[y]) })
	pool := make([]dirac.CardID, n)
	h := uint64(0xcbf29ce484222325) ^ uint64(p)
	for _, c := range hand {
		h = (h ^ uint64(uint32(c))) * 0x100000001b3
	}
	r := dirac.NewRand(h, 0x144)
	if sl.possSt == nil {
		sl.possSt = new(dirac.State)
	}
	w := sl.possSt
	vals := make([]float64, k)
	for i := range vals {
		w.CopyFrom(s)
		copy(pool, buf[:n])
		w.DealHidden(p, &r, pool)
		vals[i] = float64(z.ev.ask(w, d).value)
	}
	z.ev.ask(s, d) // leave the slot's row encoding the real position
	return possStats(float64(val), vals)
}

// possStats summarises the other hands' values against the hand's own value (PossNF floats).
func possStats(v float64, vals []float64) []float32 {
	k := float64(len(vals))
	var below, mean, sq float64
	for _, x := range vals {
		switch {
		case x < v:
			below++
		case x == v:
			below += 0.5
		}
		mean += x
	}
	mean /= k
	for _, x := range vals {
		sq += (x - mean) * (x - mean)
	}
	sorted := slices.Clone(vals)
	slices.Sort(sorted)
	q := func(f float64) float64 { return sorted[min(len(sorted)-1, int(f*k))] }
	return []float32{float32(below / k), float32(mean), float32(math.Sqrt(sq / k)), float32(v - mean),
		float32(q(0.25)), float32(q(0.75))}
}

// OpenLog returns the logged openings (Config.OpenLog) of games that have ended since the last call, and forgets
// them. Call between steps.
func (e *Env) OpenLog() []OpenRec {
	e.mu.Lock()
	defer e.mu.Unlock()
	var out []OpenRec
	keep := e.openLog[:0]
	for _, r := range e.openLog {
		if r.done {
			out = append(out, *r)
		} else {
			keep = append(keep, r)
		}
	}
	e.openLog = keep
	return out
}

// openDone marks the slot's logged opening (if any) as belonging to a finished game.
func (e *Env) openDone(sl *slot) {
	if sl.orec != nil {
		e.mu.Lock()
		sl.orec.done = true
		e.mu.Unlock()
		sl.orec = nil
	}
}
