// Package organic runs many dirac games side by side for a model that makes every decision itself, and describes
// each position from the deciding player's side only (no opponent hand, library order or decklist).
//
// Cards are identified by their FDN pool CardID, which never moves. What a card does is exported once from the
// pool table's compiled rule programs (CardTables): the model learns what each program step means from its own games.
package organic

import (
	"math/bits"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// Card program layout. Every float is a raw rules fact scaled to roughly [0, 2]; nothing is a rating.
const (
	MaxAb  = 8  // abilities per card (FDN pool max: 6)
	MaxIns = 12 // program steps per ability (FDN pool max: 10)

	CardNF = 80  // per-card floats
	AbNI   = 8   // per-ability ints (embedding ids, 0 = none)
	AbNF   = 128 // per-ability floats
	InsNI  = 4   // per-step ints: op+1, object ref+1, amount kind+1, filter controller+1
	InsNF  = 20  // per-step floats: amounts and the filter's types

	// Embedding vocabulary sizes for the ints above (ids are clamped into range).
	VocabAbKind  = 8
	VocabTrig    = 256
	VocabStatic  = 512
	VocabRepl    = 256
	VocabTgtKind = 64
	VocabCtrl    = 8
	VocabWhose   = 32
	VocabOp      = 257
	VocabRef     = 64
	VocabVKind   = 64
)

// CardTables is the pool's card programs, flattened row-major: card, ability, step, feature.
type CardTables struct {
	N     int
	Names []string
	CardF []float32 // N*CardNF
	AbI   []int32   // N*MaxAb*AbNI
	AbF   []float32 // N*MaxAb*AbNF
	InsI  []int32   // N*MaxAb*MaxIns*InsNI
	InsF  []float32 // N*MaxAb*MaxIns*InsNF
}

func clampID(v, vocab int) int32 {
	if v < 0 {
		return 0
	}
	if v >= vocab {
		return int32(vocab - 1)
	}
	return int32(v)
}

func bitsInto(dst []float32, m uint64, n int) {
	for i := 0; i < n; i++ {
		if m>>uint(i)&1 != 0 {
			dst[i] = 1
		}
	}
}

func manaTotal(c kop.ManaCost) int {
	t := int(c.Generic)
	for _, p := range c.Pips {
		t += int(p)
	}
	for _, h := range c.Hyb {
		if h != 0 {
			t++
		}
	}
	return t
}

func manaInto(dst []float32, c kop.ManaCost) {
	dst[0] = float32(c.Generic) / 5
	for i := 0; i < kop.NumManaKinds && i < 6; i++ {
		dst[1+i] = float32(c.Pips[i]) / 3
	}
	dst[7] = float32(c.X)
}

func (ct *CardTables) filterInto(t *kop.Table, f kop.FilterID, dst []float32) (ctrl int32) {
	if f == 0 || int(f) >= len(t.Filters) {
		return 0
	}
	fl := &t.Filters[f]
	bitsInto(dst, uint64(fl.Types), 16)
	return clampID(int(fl.Ctrl)+1, VocabCtrl)
}

// BuildCardTables exports every pool card's printed facts and rule programs.
func BuildCardTables(t *kop.Table) *CardTables {
	n := len(t.Cards)
	ct := &CardTables{
		N:     n,
		Names: make([]string, n),
		CardF: make([]float32, n*CardNF),
		AbI:   make([]int32, n*MaxAb*AbNI),
		AbF:   make([]float32, n*MaxAb*AbNF),
		InsI:  make([]int32, n*MaxAb*MaxIns*InsNI),
		InsF:  make([]float32, n*MaxAb*MaxIns*InsNF),
	}
	for c := 0; c < n; c++ {
		cd := &t.Cards[c]
		ct.Names[c] = t.CardName(kop.CardID(c))
		f := ct.CardF[c*CardNF : (c+1)*CardNF]
		bitsInto(f[0:16], uint64(cd.Types), 16)
		bitsInto(f[16:22], uint64(cd.Colors), 6)
		manaInto(f[22:30], cd.Cost)
		f[30] = float32(manaTotal(cd.Cost)) / 8
		f[31] = float32(cd.Power) / 5
		f[32] = float32(cd.Toughness) / 5
		f[33] = float32(cd.Loyalty) / 5
		bitsInto(f[34:66], uint64(cd.Keywords), 32)
		f[66] = float32(manaTotal(cd.Kicker)) / 5
		f[67] = float32(manaTotal(cd.AltCost)) / 5
		f[68] = float32(manaTotal(cd.EquipCost)) / 5
		f[69] = float32(cd.WardN) / 3
		if cd.Enchant.Kind != 0 {
			f[70] = 1
		}
		f[71] = float32(cd.Timing) / 4
		f[72] = float32(len(cd.Abilities)) / 6
		f[73] = float32(bits.OnesCount32(uint32(cd.Keywords))) / 4
		for a := 0; a < len(cd.Abilities) && a < MaxAb; a++ {
			ab := &cd.Abilities[a]
			ai := ct.AbI[(c*MaxAb+a)*AbNI : (c*MaxAb+a+1)*AbNI]
			af := ct.AbF[(c*MaxAb+a)*AbNF : (c*MaxAb+a+1)*AbNF]
			ai[0] = clampID(int(ab.Kind)+1, VocabAbKind)
			switch ab.Kind {
			case kop.AbTriggered:
				ai[1] = clampID(int(ab.Trig.Event)+1, VocabTrig)
				ai[7] = clampID(int(ab.Trig.Whose)+1, VocabWhose)
				bitsInto(af[102:110], uint64(ab.Trig.Flags), 8)
				ct.filterInto(t, ab.Trig.Filter, af[110:126])
				if ab.Trig.Filter != 0 && int(ab.Trig.Filter) < len(t.Filters) {
					switch t.Filters[ab.Trig.Filter].Ctrl {
					case kop.CtrlYou:
						af[126] = 1
					case kop.CtrlOpp:
						af[127] = 1
					}
				}
			case kop.AbStatic:
				ai[2] = clampID(int(ab.Static.Kind)+1, VocabStatic)
				af[59] = float32(ab.Static.A) / 3
				af[60] = float32(ab.Static.B) / 3
				bitsInto(af[64:96], uint64(ab.Static.Kw), 32)
				ct.filterInto(t, ab.Static.Filter, af[110:126])
			case kop.AbReplacement:
				ai[3] = clampID(int(ab.Repl.Kind)+1, VocabRepl)
			}
			manaInto(af[0:8], ab.Cost.Mana)
			bitsInto(af[8:40], uint64(ab.Cost.Flags), 32)
			af[40] = float32(ab.Cost.N) / 3
			af[41] = float32(ab.NTargets)
			if ab.NTargets > 0 {
				ai[4] = clampID(int(ab.Targets[0].Kind)+1, VocabTgtKind)
				ai[5] = ct.filterInto(t, ab.Targets[0].Filter, af[42:58])
				if ab.Targets[0].UpTo {
					af[58] = 1
				}
			}
			if ab.NTargets > 1 {
				ai[6] = clampID(int(ab.Targets[1].Kind)+1, VocabTgtKind)
			}
			af[61] = float32(ab.ManaN) / 3
			af[62] = float32(ab.NModes) / 3
			af[63] = float32(ab.ModesPick) / 3
			bitsInto(af[96:102], uint64(ab.ManaColors), 6)
			for k := 0; k < len(ab.Prog) && k < MaxIns; k++ {
				in := &ab.Prog[k]
				ii := ct.InsI[((c*MaxAb+a)*MaxIns+k)*InsNI : ((c*MaxAb+a)*MaxIns+k+1)*InsNI]
				iff := ct.InsF[((c*MaxAb+a)*MaxIns+k)*InsNF : ((c*MaxAb+a)*MaxIns+k+1)*InsNF]
				ii[0] = clampID(int(in.Op)+1, VocabOp)
				ii[1] = clampID(int(in.Obj)+1, VocabRef)
				ii[2] = clampID(int(in.A.K)+1, VocabVKind)
				if in.A.K == kop.VConst {
					iff[0] = float32(in.A.N) / 5
				}
				if in.B.K == kop.VConst {
					iff[1] = float32(in.B.N) / 5
				}
				iff[2] = float32(in.C) / 5
				if in.F != 0 {
					iff[3] = 1
				}
				ii[3] = ct.filterInto(t, in.F, iff[4:20])
			}
		}
	}
	return ct
}
