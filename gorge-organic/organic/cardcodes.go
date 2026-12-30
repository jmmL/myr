package organic

// Exp 347: codes the card export (cards.go, cardsx.go) leaves out or merges, each named exactly.
//
// Every extension instruction (kop.OpExt) has one op id, and cards.go passes which effect it is only as the amount
// A.N / 5. Many references, player selectors, target kinds and filter predicates are numbered from 200 up, past the end
// of those ids' vocabularies, so all of them share the last id. The rows below hold the code
// itself (raw value + 1), and 0 wherever cards.go already gives the code its own id. They are read by a model through
// embeddings that start at zero, so a net trained without them plays exactly as before until training moves them.
//
// A code's row is its engine value, so a value may never move or be reused once merged. Hand-written ones are pinned by
// dirac/kop/testdata/ordinals.tsv, manifest ones by their entry's value line once it is final (TestCodesAreFinal: none
// may stay "value: next"). A new effect takes a free value, whose row no net has trained.

import (
	"fmt"

	"github.com/adams-shaun/gorge/dirac/kop"
)

const (
	AbCodeNI  = 3 // per ability: a trigger's Whose, the first and second target's kind
	InsCodeNI = 4 // per step: extension effect, object reference, its filter's predicate, that filter's first Or alternative's
	TgtCodeNI = 6 // per ability: predicate and first Or alternative's, for the filter slots 0..2 of cardsx.go

	VocabExt  = 1024 // extension effects (kop.NumExtOps is far below)
	VocabCode = 257  // every other code is a byte
)

// CardCodes is the pool's exact codes, flattened row-major like CardTables.
type CardCodes struct {
	N   int
	Ab  []int32 // N*MaxAb*AbCodeNI
	Ins []int32 // N*MaxAb*MaxIns*InsCodeNI
	Tgt []int32 // N*MaxAb*TgtCodeNI
}

// overflow is v's row when clampID(v+1, vocab) lands on the shared last id, else 0.
func overflow(v uint8, vocab int) int32 {
	if int(v)+1 >= vocab-1 {
		return int32(v) + 1
	}
	return 0
}

func predCodes(t *kop.Table, f kop.FilterID, dst []int32) {
	if f == 0 || int(f) >= len(t.Filters) {
		return
	}
	fl := &t.Filters[f]
	dst[0] = overflow(uint8(fl.Pred), VocabPred)
	if o := fl.Or; o != 0 && int(o) < len(t.Filters) {
		dst[1] = overflow(uint8(t.Filters[o].Pred), VocabPred)
	}
}

// BuildCardCodes exports the exact codes of every pool card. An effect number without a row is an error: clamping it
// would merge effects again.
func BuildCardCodes(t *kop.Table) (*CardCodes, error) {
	n := len(t.Cards)
	cc := &CardCodes{N: n, Ab: make([]int32, n*MaxAb*AbCodeNI), Ins: make([]int32, n*MaxAb*MaxIns*InsCodeNI),
		Tgt: make([]int32, n*MaxAb*TgtCodeNI)}
	for c := 0; c < n; c++ {
		cd := &t.Cards[c]
		for a := 0; a < len(cd.Abilities) && a < MaxAb; a++ {
			ab, r := &cd.Abilities[a], c*MaxAb+a
			ai, ti := cc.Ab[r*AbCodeNI:(r+1)*AbCodeNI], cc.Tgt[r*TgtCodeNI:(r+1)*TgtCodeNI]
			switch ab.Kind {
			case kop.AbTriggered:
				ai[0] = overflow(uint8(ab.Trig.Whose), VocabWhose)
				predCodes(t, ab.Trig.Filter, ti[4:6])
			case kop.AbStatic:
				predCodes(t, ab.Static.Filter, ti[4:6])
			}
			for j := 0; j < 2 && j < int(ab.NTargets); j++ {
				ai[1+j] = overflow(uint8(ab.Targets[j].Kind), VocabTgtKind)
				predCodes(t, ab.Targets[j].Filter, ti[2*j:2*j+2])
			}
			for k := 0; k < len(ab.Prog) && k < MaxIns; k++ {
				in, s := &ab.Prog[k], r*MaxIns+k
				ii := cc.Ins[s*InsCodeNI : (s+1)*InsCodeNI]
				if in.Op == kop.OpExt {
					x := int(in.Ext())
					if x <= 0 || x >= VocabExt || in.A.K != kop.VConst {
						return nil, fmt.Errorf("organic: %s: extension effect %d has no network row (1..%d)",
							t.CardName(kop.CardID(c)), x, VocabExt-1)
					}
					ii[0] = int32(x)
				}
				ii[1] = overflow(uint8(in.Obj), VocabRef)
				predCodes(t, in.F, ii[2:4])
			}
		}
	}
	return cc, nil
}

// ExtNames is every named extension effect's number, for a net's record of what its rows mean.
func ExtNames() map[string]int {
	out := map[string]int{}
	for x := kop.ExtOp(1); x < kop.NumExtOps; x++ {
		if s := x.String(); s != "Ext(?)" {
			out[s] = int(x)
		}
	}
	return out
}
