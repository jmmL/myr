package organic

import (
	"os"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/manifest"
)

// codeTable is a pool of one card per program, each with one spell ability.
func codeTable(progs ...[]kop.Instr) *kop.Table {
	t := &kop.Table{Filters: make([]kop.Filter, 1)}
	for _, p := range progs {
		t.Cards = append(t.Cards, kop.CardDef{Abilities: []kop.Ability{{Kind: kop.AbSpell, Prog: p}}})
	}
	return t
}

// TestCardCodesTellEffectsApart (exp 347): two cards that differ only in their extension effect, or only in a high
// reference, read alike in cards.go's ids and apart in the codes; a code cards.go names itself stays 0.
func TestCardCodesTellEffectsApart(t *testing.T) {
	ref := func(r kop.Ref) kop.Instr { return kop.Instr{Op: kop.OpDraw, Obj: r} }
	tb := codeTable([]kop.Instr{kop.ExtInstr(kop.ExtExtort)}, []kop.Instr{kop.ExtInstr(kop.ExtVote)},
		[]kop.Instr{ref(kop.RefConvoked)}, []kop.Instr{ref(kop.RefSrcOwner)}, []kop.Instr{ref(kop.RefController)})
	ct := BuildCardTables(tb)
	cc, err := BuildCardCodes(tb)
	if err != nil {
		t.Fatal(err)
	}
	ids := func(c int) [4]int32 { return [4]int32(ct.InsI[c*MaxAb*MaxIns*InsNI:]) }
	code := func(c int) [InsCodeNI]int32 { return [InsCodeNI]int32(cc.Ins[c*MaxAb*MaxIns*InsCodeNI:]) }
	if ids(0) != ids(1) || ids(2) != ids(3) {
		t.Fatal("cards.go tells these apart by itself now: the codes may be redundant")
	}
	for c, want := range [][InsCodeNI]int32{{int32(kop.ExtExtort)}, {int32(kop.ExtVote)}, {0, int32(kop.RefConvoked) + 1},
		{0, int32(kop.RefSrcOwner) + 1}, {}} {
		if code(c) != want {
			t.Errorf("card %d: codes %v, want %v", c, code(c), want)
		}
	}
}

// TestCardCodesRefuseUnknown: an effect past the rows is an error, never a shared row.
func TestCardCodesRefuseUnknown(t *testing.T) {
	if int(kop.NumExtOps) > VocabExt {
		t.Fatalf("kop.NumExtOps %d is past VocabExt %d: nets need more rows", kop.NumExtOps, VocabExt)
	}
	for _, x := range []kop.ExtOp{kop.ExtNone, VocabExt} {
		if _, err := BuildCardCodes(codeTable([]kop.Instr{kop.ExtInstr(x)})); err == nil {
			t.Errorf("effect %d was exported", x)
		}
	}
}

// TestCardCodesPools: every pool's effects export, are named, and an FDN row is the same in the union pool.
func TestCardCodesPools(t *testing.T) {
	cardsettest.Require(t, "fdn")
	build := func(set string) *CardCodes {
		s, err := cardset.ByName(set)
		if err != nil {
			t.Fatal(err)
		}
		p, err := s.Pool()
		if err != nil {
			t.Fatal(err)
		}
		cc, err := BuildCardCodes(p)
		if err != nil {
			t.Fatal(err)
		}
		return cc
	}
	f, u := build("fdn"), build("fdnblbmh3")
	for _, p := range [][2][]int32{{f.Ab, u.Ab}, {f.Ins, u.Ins}, {f.Tgt, u.Tgt}} {
		for i := range p[0] {
			if p[0][i] != p[1][i] {
				t.Fatalf("an FDN row's code differs in the union pool (%d, %d)", p[0][i], p[1][i])
			}
		}
	}
	named, seen := map[int32]bool{}, 0
	for _, n := range ExtNames() {
		named[int32(n)] = true
	}
	for i := 0; i < len(u.Ins); i += InsCodeNI {
		if x := u.Ins[i]; x != 0 {
			if seen++; !named[x] {
				t.Errorf("effect %d has no name", x)
			}
		}
	}
	if seen == 0 {
		t.Error("no extension effect in fdnblbmh3")
	}
}

// TestCodesAreFinal: a code's number is a row of every trained network, so no manifest entry may keep a provisional one
// ("value: next"), which moves when another entry is added.
func TestCodesAreFinal(t *testing.T) {
	tree, err := manifest.Read(os.DirFS(".."))
	if err != nil {
		t.Fatal(err)
	}
	for _, e := range tree.Entries {
		if e.Next {
			t.Errorf("%s has no final number: before this merges, run kmanifest assign --base <the branch it lands on>", e.Path)
		}
	}
}
