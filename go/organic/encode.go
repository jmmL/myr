package organic

import (
	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// Token floats (TokNF = 64):
//
//	0 is player   1 life/20   2 hand/7   3 library/40   4 graveyard/20   5 lands played this turn   6-11 mana pool/3
//	12 tapped  13 attacking  14 blocking  15 summoning sick  16 face down  17 token  18 damage/5
//	19 power/5  20 toughness/5  21 +1/+1 counters/3  22 -1/-1 counters/3  23 other counters/3
//	24 attached to something  25 is being attacked (player)  26 graveyard/exile recency  27 stack depth from top/5
//	28 X on the stack/5  29 controlled by me  30 owned by me  31-62 current keywords (battlefield; printed elsewhere)
//
// Token ints (TokNI = 8):
//
//	0 pool card+1 (0: none or hidden)  1 zone code  2 controller (0 me, 1 opponent)  3 ability+1 (stack abilities)
//	4 attached-to token+1  5 blocked attacker token+1  6 stack kind (1 spell, 2 activated, 3 triggered)
//	7 first target token+1 (stack entries)
//
// Summary floats (GloNF = 24):
//
//	0 turn/20  1 my turn  2 options/20  3 I started  4 a spell is being cast (targets/modes)  5 its X/5
//	6 lands I played this turn  7 lands the opponent played  8 stack size/5  9 my hand/7  10 opponent hand/7
//	11 my library/40  12 opponent library/40  13 my life/20  14 opponent life/20  15 pregame (mulligans)
//
// Summary ints (GloNI = 8):
//
//	0 decision kind  1 choice kind  2 step+1  3 card being cast+1  4 its ability+1  5 target slot+1
//
// Option ints (OptNI = 6):
//
//	0 action kind  1 source token+1  2 target token+1  3 ability+1 (activate; 0 = the card's spell)  4 mode (clamped)
//
// Option floats (OptNF = 4): 0 mode/5  1 kicked  2 flashback  3 face cast

func rel(owner, me uint8) int32 {
	if owner == me {
		return 0
	}
	return 1
}

func (e *Env) encode(sl *slot, i int, st *Stats) {
	e.encodeAt(sl, &sl.s, &sl.d, i, st)
	if e.pk != nil {
		e.peek(sl, i) // training-only targets, real decisions only (peek.go)
	}
}

// encodeAt writes row i from s at d, seen by d.Player: the slot's game, or a search world of it (search.go).
func (e *Env) encodeAt(sl *slot, s *dirac.State, d *dirac.Decision, i int, st *Stats) {
	e.rowSlot[i] = sl // the row's token objects are this encoder's (rows are shared by a slot's play-outs and trees)
	T, O := e.cfg.Tokens, e.cfg.Options
	b := e.b
	tf := b.TokF[i*T*TokNF : (i+1)*T*TokNF]
	ti := b.TokI[i*T*TokNI : (i+1)*T*TokNI]
	gf := b.GloF[i*GloNF : (i+1)*GloNF]
	gi := b.GloI[i*GloNI : (i+1)*GloNI]
	of := b.OptF[i*O*OptNF : (i+1)*O*OptNF]
	oi := b.OptI[i*O*OptNI : (i+1)*O*OptNI]
	clear(tf)
	clear(ti)
	clear(gf)
	clear(gi)
	clear(of)
	clear(oi)

	p, m := &sl.p, sl.m
	me := d.Player
	opp := 1 - me
	s.Project(p)
	for k := 0; k < int(p.NObj); k++ {
		sl.tokOf[k] = -1
	}
	sl.tokObj = sl.tokObj[:0]
	n := 0
	full := false

	pid := func(c dirac.CardID) int32 {
		if int(c) < len(m.poolOf) && m.poolOf[c] >= 0 {
			return m.poolOf[c] + 1
		}
		return 0
	}
	newTok := func(obj int32) int {
		if n >= T {
			full = true
			return -1
		}
		k := n
		n++
		sl.tokObj = append(sl.tokObj, obj)
		return k
	}
	// visible: may the deciding player see this object's identity where it is?
	visible := func(po *dirac.ProjObj) bool {
		switch po.Zone {
		case kop.ZoneBattlefield, kop.ZoneGraveyard:
			return true
		case kop.ZoneExile:
			return po.Flags&dirac.ProjFaceDown == 0 || po.Owner == me
		case kop.ZoneHand:
			return po.Owner == me
		}
		return false
	}
	objTok := func(o int, zcode int32) int {
		po := &p.Objs[o]
		k := newTok(int32(o))
		if k < 0 {
			return -1
		}
		sl.tokOf[o] = int16(k)
		f := tf[k*TokNF : (k+1)*TokNF]
		t := ti[k*TokNI : (k+1)*TokNI]
		faceDownHidden := po.Flags&dirac.ProjFaceDown != 0 && po.Owner != me
		if !faceDownHidden {
			t[0] = pid(po.Card)
		}
		t[1] = zcode
		ctrl := po.Ctrl
		if po.Zone != kop.ZoneBattlefield {
			ctrl = po.Owner
		}
		t[2] = rel(ctrl, me)
		fl := po.Flags
		f[12] = b2f(fl&dirac.ProjTapped != 0)
		f[13] = b2f(fl&dirac.ProjAttacking != 0)
		f[14] = b2f(fl&dirac.ProjBlocking != 0)
		f[15] = b2f(fl&dirac.ProjSick != 0)
		f[16] = b2f(fl&dirac.ProjFaceDown != 0)
		f[17] = b2f(po.Token)
		f[18] = float32(po.Damage) / 5
		if po.Zone == kop.ZoneBattlefield {
			f[19] = float32(po.Power) / 5
			f[20] = float32(po.Tough) / 5
			if !faceDownHidden {
				kw, _ := s.FeatKeywords(dirac.Obj(o))
				bitsInto(f[31:63], uint64(kw), 32)
			}
		}
		other := 0
		for c, v := range po.Counters {
			switch kop.CounterKind(c) {
			case kop.CtrP1P1:
				f[21] = float32(v) / 3
			case kop.CtrM1M1:
				f[22] = float32(v) / 3
			default:
				other += int(v)
			}
		}
		f[23] = float32(other) / 3
		f[24] = b2f(po.Zone == kop.ZoneBattlefield && po.Attached != 0 && int(po.Attached) < int(p.NObj) && po.Attached != dirac.Obj(o))
		if po.Zone == kop.ZoneGraveyard || po.Zone == kop.ZoneExile {
			f[26] = float32(po.ZoneIdx) / 20
		}
		f[29] = b2f(ctrl == me)
		f[30] = b2f(po.Owner == me)
		return k
	}

	// Players: token 0 me, token 1 the opponent.
	for _, pl := range []uint8{me, opp} {
		k := newTok(-1)
		f := tf[k*TokNF : (k+1)*TokNF]
		t := ti[k*TokNI : (k+1)*TokNI]
		t[1] = ZPlayer
		t[2] = rel(pl, me)
		f[0] = 1
		f[1] = float32(p.Life[pl]) / 20
		f[2] = float32(p.HandN[pl]) / 7
		f[3] = float32(p.LibN[pl]) / 40
		f[4] = float32(p.GraveN[pl]) / 20
		f[5] = float32(p.Lands[pl])
		for c := 0; c < 6 && c < len(p.Pool[pl]); c++ {
			f[6+c] = float32(p.Pool[pl][c]) / 3
		}
		f[29] = b2f(pl == me)
		f[30] = f[29]
	}

	// Battlefields (mine, then the opponent's), then the stack, then my hand.
	for _, side := range []uint8{me, opp} {
		for o := 0; o < int(p.NObj); o++ {
			po := &p.Objs[o]
			if po.Zone == kop.ZoneBattlefield && po.Ctrl == side {
				objTok(o, ZBattlefield)
			}
		}
	}
	stackTok := [16]int{}
	for j := 0; j < int(p.NStack) && j < 16; j++ {
		stackTok[j] = -1
		se := &p.Stack[j]
		k := newTok(-1)
		if k < 0 {
			continue
		}
		stackTok[j] = k
		f := tf[k*TokNF : (k+1)*TokNF]
		t := ti[k*TokNI : (k+1)*TokNI]
		t[0] = pid(se.Card)
		t[1] = ZStack
		t[2] = rel(se.Ctrl, me)
		t[6] = int32(se.Kind) + 1
		if int(se.Ability) < MaxAb {
			t[3] = int32(se.Ability) + 1
		}
		f[27] = float32(int(p.NStack)-1-j) / 5
		f[28] = float32(se.X) / 5
		f[29] = b2f(se.Ctrl == me)
		f[30] = f[29]
		if se.Kind == 0 && int(se.Source) < int(p.NObj) {
			sl.tokObj[k] = int32(se.Source)
			sl.tokOf[se.Source] = int16(k)
		}
	}
	for o := 0; o < int(p.NObj); o++ {
		po := &p.Objs[o]
		if po.Zone == kop.ZoneHand && po.Owner == me {
			objTok(o, ZHand)
		}
	}
	// Objects an option names that are not yet tokens: shown to the decider by the choice itself.
	optN := int(d.N)
	if optN > O {
		optN = O
		st.OptTrunc++
	}
	sl.optMap = sl.optMap[:0]
	for k := 0; k < int(d.N) && len(sl.optMap) < optN; k++ {
		if len(sl.optMap) == optN-1 && int(d.N) > O && !isEnd(d.Options[int(d.N)-1]) {
			break
		}
		sl.optMap = append(sl.optMap, k)
	}
	if int(d.N) > O && len(sl.optMap) < optN { // keep the final pass/done
		sl.optMap = append(sl.optMap, int(d.N)-1)
	}
	for _, k := range sl.optMap {
		a := d.Options[k]
		for _, c := range []dirac.TCode{dirac.TCode(a.Source()), dirac.TCode(a.Target())} {
			if int(c) < int(p.NObj) && sl.tokOf[c] < 0 && optionNamesObj(a, c) {
				po := &p.Objs[c]
				z := int32(ZOffered)
				switch {
				case visible(po) && po.Zone == kop.ZoneGraveyard:
					z = ZGraveyard
				case visible(po) && po.Zone == kop.ZoneExile:
					z = ZExile
				case visible(po) && po.Zone == kop.ZoneHand:
					z = ZHand
				}
				objTok(int(c), z)
			}
		}
	}
	// Graveyards and exile, most recent first, while room remains.
	var rest [dirac.MaxObj]int32
	for _, zone := range []kop.Zone{kop.ZoneGraveyard, kop.ZoneExile} {
		for _, side := range []uint8{me, opp} {
			nr := 0
			for o := 0; o < int(p.NObj); o++ {
				po := &p.Objs[o]
				if po.Zone == zone && po.Owner == side && sl.tokOf[o] < 0 && visible(po) {
					rest[nr] = int32(o)
					nr++
				}
			}
			for x := 1; x < nr; x++ { // insertion sort, newest (highest ZoneIdx) first
				for y := x; y > 0 && p.Objs[rest[y]].ZoneIdx > p.Objs[rest[y-1]].ZoneIdx; y-- {
					rest[y], rest[y-1] = rest[y-1], rest[y]
				}
			}
			z := int32(ZGraveyard)
			if zone == kop.ZoneExile {
				z = ZExile
			}
			for x := 0; x < nr && !full; x++ {
				objTok(int(rest[x]), z)
			}
		}
	}
	if full {
		st.TokTrunc++
	}

	// Pointers between tokens.
	code := func(c dirac.TCode) int32 {
		switch {
		case int(c) < int(p.NObj):
			if k := sl.tokOf[c]; k >= 0 {
				return int32(k) + 1
			}
		case c >= dirac.StackTarget0 && c < dirac.StackTarget0+16:
			if j := int(c - dirac.StackTarget0); j < int(p.NStack) && stackTok[j] >= 0 {
				return int32(stackTok[j]) + 1
			}
		case c >= dirac.PlayerTarget0 && c < dirac.PlayerTarget0+4:
			if uint8(c-dirac.PlayerTarget0) == me {
				return 1
			}
			return 2
		}
		return 0
	}
	for k := 0; k < n; k++ {
		o := sl.tokObj[k]
		if o < 0 || ti[k*TokNI+1] == ZStack {
			continue
		}
		po := &p.Objs[o]
		if po.Zone != kop.ZoneBattlefield {
			continue
		}
		if po.Attached != dirac.Obj(o) && tf[k*TokNF+24] != 0 {
			ti[k*TokNI+4] = code(dirac.TCode(po.Attached))
		}
		if po.Flags&dirac.ProjBlocking != 0 {
			ti[k*TokNI+5] = code(dirac.TCode(po.Blocks))
		}
		if po.Flags&dirac.ProjAttacking != 0 {
			if t := code(po.Attacks); t == 1 || t == 2 {
				tf[(int(t)-1)*TokNF+25] = 1
			}
		}
	}
	for j := 0; j < int(p.NStack) && j < 16; j++ {
		if k := stackTok[j]; k >= 0 {
			ti[k*TokNI+7] = code(p.Stack[j].Targets[0])
		}
	}
	b.NTok[i] = int32(n)

	// Summary.
	gf[0] = float32(p.Turn) / 20
	gf[1] = b2f(p.Active == me)
	gf[2] = float32(len(sl.optMap)) / 20
	gf[3] = b2f(sl.starter == me)
	gi[0] = int32(d.Kind)
	gi[1] = clampID(int(d.Sub), VocabChoice)
	gi[2] = clampID(int(p.Step)+1, VocabStep)
	if card, ab, _, ok := s.Building(); ok {
		gf[4] = 1
		gi[3] = pid(card)
		if int(ab) < MaxAb {
			gi[4] = int32(ab) + 1
		}
		if _, x, ok := s.BuildingCast(); ok {
			gf[5] = float32(x) / 5
		}
		if slot, ok := s.BuildTargetSlot(); ok {
			gi[5] = int32(slot) + 1
		}
	}
	gf[6] = float32(p.Lands[me])
	gf[7] = float32(p.Lands[opp])
	gf[8] = float32(p.NStack) / 5
	gf[9] = float32(p.HandN[me]) / 7
	gf[10] = float32(p.HandN[opp]) / 7
	gf[11] = float32(p.LibN[me]) / 40
	gf[12] = float32(p.LibN[opp]) / 40
	gf[13] = float32(p.Life[me]) / 20
	gf[14] = float32(p.Life[opp]) / 20
	gf[15] = b2f(d.Kind == dirac.DkMulligan || p.Turn == 0)

	// Options.
	for j, k := range sl.optMap {
		a := d.Options[k]
		o := oi[j*OptNI : (j+1)*OptNI]
		f := of[j*OptNF : (j+1)*OptNF]
		kind := a.Kind()
		o[0] = clampID(int(kind), VocabAction)
		if optionNamesObj(a, dirac.TCode(a.Source())) || kind == dirac.AkOrder {
			o[1] = code(dirac.TCode(a.Source()))
		}
		o[2] = code(dirac.TCode(a.Target()))
		mode := int(a.Mode())
		switch kind {
		case dirac.AkActivate:
			if mode < MaxAb {
				o[3] = int32(mode) + 1
			}
		case dirac.AkCast:
			f[1] = b2f(mode&1 != 0)
			f[2] = b2f(mode&2 != 0)
			f[3] = b2f(mode&4 != 0)
		}
		o[4] = clampID(mode, VocabMode)
		f[0] = float32(mode) / 5
	}
	b.NOpt[i] = int32(len(sl.optMap))
	b.Seat[i] = int32(me)
	b.Game[i] = sl.game
	b.Deal[i] = int32(sl.deal)
}

// optionNamesObj: does option a's code c name an object (rather than an unused field)?
func optionNamesObj(a dirac.Action, c dirac.TCode) bool {
	if c == dirac.NoTarget {
		return false
	}
	switch a.Kind() {
	case dirac.AkPass, dirac.AkDone, dirac.AkKeep, dirac.AkMulligan, dirac.AkMode:
		return false
	case dirac.AkOrder:
		return dirac.TCode(a.Source()) == c
	case dirac.AkChoose:
		return dirac.TCode(a.Source()) == c && c != 0 || dirac.TCode(a.Target()) == c && c != 0
	}
	return true
}

func isEnd(a dirac.Action) bool { return a.Kind() == dirac.AkPass || a.Kind() == dirac.AkDone }

func b2f(v bool) float32 {
	if v {
		return 1
	}
	return 0
}
