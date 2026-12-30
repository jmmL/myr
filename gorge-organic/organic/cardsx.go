package organic

// Exp 227: card inputs the first export (cards.go) leaves out. Every row here is extra, read by a model through
// zero-initialised layers, so a net trained without them plays exactly as before until training moves those layers.
//
//   - CardXI: a card's own subtypes (cards.go exports none), as stable ids.
//   - FXI / FXF: every filter a card program names, in full: excluded types, colours, zone, flag words, the extra
//     predicate (a PredProg filter's first literals), required and excluded subtypes, the owner, and the first Or
//     alternative. cards.go keeps only a filter's types and controller (exp 217 audit: half of all cards lose a
//     condition, 65% in MH3).
//
// Subtypes are named by a hash of their name, never by their Table.Subtypes index, which shifts as a pool grows
// (the same trap as a step's C operand, exp 217). Per-ability filter slots: 0 the first target's filter, 1 the
// second target's, 2 a trigger's or static's filter, 3+k program step k's filter.

import (
	"hash/fnv"
	"math/bits"
	"strings"

	"github.com/adams-shaun/gorge/dirac/kop"
)

const (
	CardXNI = 8          // own subtype ids per card
	FSlots  = 3 + MaxIns // filter slots per ability
	FXNI    = 8          // per-filter ints
	FXNF    = 144        // per-filter floats

	VocabSub   = 1024 // subtype ids: 1 + fnv32a(name) % 1023 (0 = none)
	VocabPred  = 64
	VocabOwner = 8
	VocabWord  = 512 // filter-program words
)

// CardTablesX is the exp 227 rows, flattened row-major like CardTables.
type CardTablesX struct {
	N      int
	CardXI []int32   // N*CardXNI
	FXI    []int32   // N*MaxAb*FSlots*FXNI
	FXF    []float32 // N*MaxAb*FSlots*FXNF
}

// ManySubtypes stands for a card with more subtypes than CardXNI (a changeling).
const ManySubtypes = "<every creature type>"

// SubID is a subtype's stable id.
func SubID(name string) int32 {
	if name == "" {
		return 0
	}
	h := fnv.New32a()
	h.Write([]byte(strings.ToLower(name)))
	return int32(1 + h.Sum32()%uint32(VocabSub-1))
}

func subAt(t *kop.Table, idx1 uint8) int32 { // a filter's Sub-style field: subtype index+1, 0 = none
	if idx1 == 0 || int(idx1)-1 >= len(t.Subtypes) {
		return 0
	}
	return SubID(t.Subtypes[idx1-1])
}

func constOf(v kop.ValueRef) (float32, bool) {
	if v.K == kop.VConst {
		return float32(v.N), true
	}
	return 0, false
}

// filterX writes one filter's row. Zero filter: the row stays zero.
func filterX(t *kop.Table, f kop.FilterID, xi []int32, xf []float32) {
	if f == 0 || int(f) >= len(t.Filters) {
		return
	}
	fl := &t.Filters[f]
	bitsInto(xf[0:16], uint64(fl.NotTypes), 16)
	bitsInto(xf[16:22], uint64(fl.Colors), 6)
	bitsInto(xf[22:28], uint64(fl.NotColors), 6)
	if z := int(fl.Zone); z < 16 {
		xf[28+z] = 1
	}
	bitsInto(xf[44:60], uint64(fl.Flags), 16)
	bitsInto(xf[60:92], uint64(fl.Flags2), 32)
	xi[0] = clampID(int(fl.Pred)+1, VocabPred)
	if fl.Pred == kop.PredProg {
		if id := int(fl.PredN); id > 0 && id < len(t.FilterProgs) {
			lits := t.FilterProgs[id].Lits
			xf[98] = float32(len(lits)) / 3
			for j := 0; j < 2 && j < len(lits); j++ {
				xi[4+j] = clampID(int(lits[j].W)+1, VocabWord)
				xf[99+2*j] = b2f(lits[j].Neg)
				if n, ok := constOf(lits[j].V); ok {
					xf[100+2*j] = n / 5
				}
			}
		}
	} else {
		xf[92] = float32(fl.PredN) / 5 // a plain predicate's bound (PredProg's PredN is a table index)
	}
	if n, ok := constOf(fl.PredV); ok {
		xf[93] = n / 5
	} else if fl.PredV.K != 0 {
		xf[93] = -1
	}
	xf[94] = b2f(fl.Or != 0)
	xf[95] = b2f(fl.Each)
	xf[96] = b2f(fl.PickSumMax.K != 0)
	xf[97] = 1
	xi[1] = subAt(t, fl.Sub)
	xi[2] = subAt(t, fl.NotSub)
	if xi[2] == 0 {
		xi[2] = subAt(t, fl.NotSubs[0])
	}
	xi[3] = clampID(int(fl.Owner)+1, VocabOwner)
	n := 0
	for o := fl.Or; o != 0 && int(o) < len(t.Filters) && n < 8; o = t.Filters[o].Or {
		if n == 0 {
			alt := &t.Filters[o]
			bitsInto(xf[103:119], uint64(alt.Types), 16)
			bitsInto(xf[119:125], uint64(alt.Colors), 6)
			xi[6] = subAt(t, alt.Sub)
			xi[7] = clampID(int(alt.Pred)+1, VocabPred)
		}
		n++
	}
	xf[102] = float32(n) / 3
	bitsInto(xf[125:141], uint64(fl.Types), 16)
}

// BuildCardTablesX exports the exp 227 rows for every pool card.
func BuildCardTablesX(t *kop.Table) *CardTablesX {
	n := len(t.Cards)
	cx := &CardTablesX{N: n, CardXI: make([]int32, n*CardXNI),
		FXI: make([]int32, n*MaxAb*FSlots*FXNI), FXF: make([]float32, n*MaxAb*FSlots*FXNF)}
	for c := 0; c < n; c++ {
		cd := &t.Cards[c]
		ci := cx.CardXI[c*CardXNI : (c+1)*CardXNI]
		var subs []int32
		for w := range cd.Subtypes {
			for m := cd.Subtypes[w]; m != 0; m &= m - 1 {
				if i := w*64 + bits.TrailingZeros64(m); i < len(t.Subtypes) {
					subs = append(subs, SubID(t.Subtypes[i]))
				}
			}
		}
		if len(subs) > CardXNI {
			// a changeling (every creature type): any 8 of them would depend on which types the pool holds
			ci[0] = SubID(ManySubtypes)
		} else {
			copy(ci, subs)
		}
		for a := 0; a < len(cd.Abilities) && a < MaxAb; a++ {
			ab := &cd.Abilities[a]
			slot := func(s int) ([]int32, []float32) {
				r := (c*MaxAb+a)*FSlots + s
				return cx.FXI[r*FXNI : (r+1)*FXNI], cx.FXF[r*FXNF : (r+1)*FXNF]
			}
			for j := 0; j < 2 && j < int(ab.NTargets); j++ {
				xi, xf := slot(j)
				filterX(t, ab.Targets[j].Filter, xi, xf)
			}
			switch ab.Kind {
			case kop.AbTriggered:
				xi, xf := slot(2)
				filterX(t, ab.Trig.Filter, xi, xf)
			case kop.AbStatic:
				xi, xf := slot(2)
				filterX(t, ab.Static.Filter, xi, xf)
			}
			for s := 0; s < len(ab.Prog) && s < MaxIns; s++ {
				xi, xf := slot(3 + s)
				filterX(t, ab.Prog[s].F, xi, xf)
			}
		}
	}
	return cx
}
