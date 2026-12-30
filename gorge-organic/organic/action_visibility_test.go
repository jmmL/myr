package organic

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
)

func TestEncoderOptionReferences(t *testing.T) {
	no := dirac.NoTarget
	player := dirac.PlayerTarget0 + 1
	tests := []struct {
		name       string
		kind       dirac.ActionKind
		sub        dirac.ChoiceKind
		source     dirac.TCode
		target     dirac.TCode
		mode       uint8
		wantSource dirac.TCode
		wantTarget dirac.TCode
	}{
		{"pass placeholders", dirac.AkPass, dirac.ChNone, 0, 0, 0, no, no},
		{"land with object zero", dirac.AkPlayLand, dirac.ChNone, 0, 0, 0, 0, no},
		{"cast with alternate face ordinal", dirac.AkCast, dirac.ChNone, 3, 1, 4, 3, no},
		{"mutation target chosen later", dirac.AkMutate, dirac.ChNone, 3, 0, 0, 3, no},
		{"ordinary activation", dirac.AkActivate, dirac.ChNone, 8, 0, 2, 8, no},
		{"attack with object zero", dirac.AkAttack, dirac.ChNone, 0, player, 0, 0, player},
		{"block object zero", dirac.AkBlock, dirac.ChNone, 7, 0, 0, 7, 0},
		{"target object zero", dirac.AkTarget, dirac.ChNone, 0, 0, 0, no, 0},
		{"scry can show object zero", dirac.AkChoose, dirac.ChScry, 0, 0, 1, 0, no},
		{"hybrid pip is scalar", dirac.AkChoose, dirac.ChGenPip, 0, 0, 2, no, no},
		{"type ordinal aliases object two", dirac.AkChoose, dirac.ChGenType, 0, 2, 19, no, no},
		{"trigger ordinal aliases object zero", dirac.AkOrder, dirac.ChNone, 3, 0, 0, 3, no},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			d := &dirac.Decision{Sub: tt.sub}
			a := dirac.MakeAction(tt.kind, tt.source, tt.target, tt.mode)
			s, q := optionReferences(d, a)
			if s != tt.wantSource || q != tt.wantTarget {
				t.Fatalf("references (%d, %d), want (%d, %d)", s, q, tt.wantSource, tt.wantTarget)
			}
		})
	}
}

func TestEncoderHiddenOffers(t *testing.T) {
	a := dirac.MakeAction(dirac.AkChoose, 0, 0, 0)
	d := &dirac.Decision{Kind: dirac.DkChoose, Sub: dirac.ChScry}
	obj := &dirac.ProjObj{Zone: kop.ZoneLibrary}
	if !choiceShowsHiddenObject(d, a, obj) {
		t.Fatal("scry choice lost the shown library card")
	}
	d.Sub = dirac.ChGenPip
	if choiceShowsHiddenObject(d, a, obj) {
		t.Fatal("hybrid payment exposed an unrelated library card")
	}
	d.Sub, obj.Owner, obj.Zone = dirac.ChDiscard, 1, kop.ZoneHand
	if !choiceShowsHiddenObject(d, a, obj) {
		t.Fatal("explicit discard choice lost the shown hand card")
	}
	d.Sub, obj.Zone = dirac.ChGenSearch, kop.ZoneExile
	if choiceShowsHiddenObject(d, a, obj) {
		t.Fatal("face-down exile exposed an opponent's card")
	}
}

// This fixture supplies the legal menu directly and compares the complete feature rows.
// It reproduces the land-action placeholder aliasing a private object at slot zero.
func TestEncoderPrivateIdentitySwaps(t *testing.T) {
	cfg := Config{Tokens: 16, Options: 8, Batch: 1}
	b := &Buffers{
		TokF: make([]float32, 16*TokNF), TokI: make([]int32, 16*TokNI), NTok: make([]int32, 1),
		GloF: make([]float32, GloNF), GloI: make([]int32, GloNI),
		OptI: make([]int32, 8*OptNI), OptF: make([]float32, 8*OptNF), NOpt: make([]int32, 1),
		Seat: make([]int32, 1), Game: make([]int64, 1), Deal: make([]int32, 1),
	}
	e := &Env{cfg: cfg, b: b, rowSlot: make([]*slot, 1)}
	sl := &slot{m: &matchup{poolOf: make([]int32, 300)}}
	for i := range sl.m.poolOf {
		sl.m.poolOf[i] = int32(i)
	}
	p := dirac.Projection{NObj: 3}
	p.Objs[1] = dirac.ProjObj{Card: 299, Zone: kop.ZoneHand}
	p.Objs[2] = dirac.ProjObj{Zone: kop.ZoneLibrary}
	p.HandN[0], p.HandN[1], p.LibN[0] = 1, 1, 1
	d := dirac.Decision{Kind: dirac.DkPriority, N: 2}
	d.Options[0] = dirac.MakeAction(dirac.AkPlayLand, 1, 0, 0)
	d.Options[1] = dirac.MakeAction(dirac.AkPass, 0, 0, 0)
	encode := func() {
		e.encodeProjection(sl, &p, &d, 0, &Stats{}, nil, func(dirac.Obj) kop.KwMask { return 0 })
	}
	p.Objs[0] = dirac.ProjObj{Zone: kop.ZoneHand, Owner: 1}
	encode()
	if slices.Contains(sl.tokObj, 0) || b.OptI[2] != 0 || b.OptI[OptNI+2] != 0 {
		t.Fatal("a priority placeholder disclosed an unseen object")
	}
	tokI, tokF := slices.Clone(b.TokI), slices.Clone(b.TokF)
	gloI, gloF := slices.Clone(b.GloI), slices.Clone(b.GloF)
	optI, optF := slices.Clone(b.OptI), slices.Clone(b.OptF)
	for i := 1; i <= 256; i++ {
		p.Objs[0].Card, p.Objs[2].Card = dirac.CardID(i), dirac.CardID(257-i)
		encode()
		if !slices.Equal(tokI, b.TokI) || !slices.Equal(tokF, b.TokF) ||
			!slices.Equal(gloI, b.GloI) || !slices.Equal(gloF, b.GloF) ||
			!slices.Equal(optI, b.OptI) || !slices.Equal(optF, b.OptF) {
			t.Fatalf("private swap %d changed the observation", i)
		}
	}

	d.Kind, d.Sub, d.N = dirac.DkChoose, dirac.ChScry, 1
	d.Options[0] = dirac.MakeAction(dirac.AkChoose, 2, 0, 1)
	encode()
	if b.OptI[1] == 0 || b.TokI[(b.OptI[1]-1)*TokNI] != 2 {
		t.Fatal("the card shown by scry must be visible and referenced")
	}
}
