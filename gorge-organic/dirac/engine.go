package dirac

import (
	"github.com/adams-shaun/gorge/dirac/kop"
)

//lockstep:const engine/rules.openingHand
const openingHand = 7

// New starts a game with the default Config (pass-elision on, no mulligan
// round). Seat 0 plays deckA, seat 1 deckB.
func New(tbl *Table, deckA, deckB []CardID, seed uint64) *State {
	return NewConfig(tbl, deckA, deckB, seed, Config{})
}

// NewConfig is New with a Config. Genesis follows gorge's genesisDeal: the
// toss is the first RNG draw (IntN(2)), then each seat in index order
// shuffles its whole library (Fisher-Yates, gorge rng.Shuffle) and draws 7.
func NewConfig(tbl *Table, deckA, deckB []CardID, seed uint64, cfg Config) *State {
	s := new(State)
	s.Init(tbl, deckA, deckB, seed, cfg)
	return s
}

// Init is NewConfig into an existing State.
func (s *State) Init(tbl *Table, deckA, deckB []CardID, seed uint64, cfg Config) {
	s.InitN(tbl, [MaxSeats][]CardID{deckA, deckB}, 2, seed, cfg)
}

// InitN starts a game of n seats (2 <= n <= MaxSeats) into an existing
// State: seat p plays decks[p]. Genesis follows gorge's genesisDeal: the
// toss is the first RNG draw, IntN over the seat count, then each seat in
// index order shuffles its library and draws 7. Objects are laid out deck by
// deck in seat order, then the sideboards. At two seats it is exactly Init.
func (s *State) InitN(tbl *Table, decks [MaxSeats][]CardID, n uint8, seed uint64, cfg Config) {
	s.InitNStart(tbl, decks, n, seed, cfg, nil)
}

// InitNStart is InitN with a scripted start (zone_start.go): after the shuffle and
// the opening deal and before the first turn begins, st's placements are
// applied. A nil st is exactly InitN. st is read here and never stored.
func (s *State) InitNStart(tbl *Table, decks [MaxSeats][]CardID, n uint8, seed uint64, cfg Config, st *Start) {
	if n < 2 || n > MaxSeats {
		panic("kernel: seat count out of range")
	}
	s.initCore(tbl, n, seed, cfg)
	ns := int(s.nSeats())
	for p := 0; p < ns; p++ {
		if len(decks[p]) > MaxDeck {
			panic("kernel: deck larger than MaxDeck")
		}
		s.pl[p].life = int16(s.startingLife())
		s.pl[p].cmd = NoObj
	}
	for p := 0; p < ns; p++ {
		for _, c := range decks[p] {
			if int(s.nobj) >= MaxObj {
				panic("kernel: decks larger than MaxObj") // a pod of full Commander decks, past the four-seat build's objects
			}
			o := s.nobj
			s.nobj++
			s.objs[o] = object{card: c, chosen: 255, zone: kop.ZoneLibrary, slot: NoSlot, acts: uint8(p) << objOwnerShift}
			s.mintBirth(o)
			s.touch(o)
			s.pl[p].libBottom(o)
		}
		// The seat's planar deck follows its library in object order, as
		// gorge's genesis deal numbers it (deck, sideboard, plane, then the
		// next seat). The projection compares object ids, so the order is
		// load-bearing.
		s.initPlanarSeat(uint8(p), &cfg)
	}
	s.initSideboards(&cfg)
	if s.g.on {
		if why := s.initStallDecks(s.k()); why != StallNone && !PlayPastInitStall {
			s.stall(why) // loud; a built matchup refuses first (stallclass.go)
		}
	}
	toss := uint8(s.rng.IntN(ns))
	for p := uint8(0); p < uint8(ns); p++ {
		// gorge's genesis deal order: the planar deck's shuffle, then the
		// commander leaves the library, then the library shuffle and hand.
		s.shufflePlanar(p)
		s.revealPlaneTop(p)
		if s.cfg&cfgCommander != 0 || cfg.SeatCommanders {
			s.cmdGenesis(p, cfg.Commanders[p])
		}
		s.shuffleOpening(p)
		for j := 0; j < openingHand; j++ {
			s.draw(p)
		}
		if s.over {
			return
		}
	}
	if st != nil {
		s.applyStart(decks, st)
	}
	s.startPl = toss
	// the active player is gorge's zero value until the first turn begins
	// (the mulligan round and the opening-hand Leyline asks come first)
	s.active = 0
	if s.mullMax > 0 {
		s.mullOrder = mullOrderFrom(toss, uint8(ns))
		s.mullCur = 0
		s.ctl = ctlMullDeclare
		return
	}
	s.g.exBase = toss // the first turn is a normal one: the rotation resumes after it
	s.beginTurn(toss)
}

// initCore sets up a blank kernel and clears all state owned by the previous game.
func (s *State) initCore(tbl *Table, n uint8, seed uint64, cfg Config) {
	clear(s.perms[:s.permHi])
	s.tyCacheReset() // static_typecache.go
	for _, c := range s.coreParts(max(s.stackHi, s.sp), max(s.pendHi, s.npend)) {
		clear(c)
	}
	s.stackHi, s.pendHi = 0, 0
	s.cold.xtSpill, s.cold.lkiSpill = s.cold.xtSpill[:0], s.cold.lkiSpill[:0]
	// the last-bearer pad's empty sentinel: a zero
	// record would name object 0, which is a real card.
	for i := range s.g.attLKI {
		s.g.attLKI[i].obj, s.g.attLKI[i].host = NoObj, NoObj
	}
	s.tbl = registerTable(tbl)
	lay := &s.k().cold
	if cfg.Commander {
		lay = &s.k().coldCmd // a partner pair's bookkeeping (zone_cmdpartner.go)
	}
	if anyPlanar(&cfg) {
		lay = &s.k().coldPlane // the planar-deck record (zone_planechase.go)
		if cfg.Commander {
			lay = &s.k().coldCmdPlane
		}
	}
	s.resetCold(lay)
	s.filtMemoReset() // a new game: no transition memo carries over (mana_filtmemo.go, mana_pcmemo.go)
	s.initPartners()
	s.g.on = s.k().gen != nil
	s.g.enteredOn = s.g.on && s.k().gen.enteredNeed
	if s.g.on && s.k().gen.graveDrawn {
		s.cfgx |= cfgxGraveDrawn
	}
	if s.g.on && s.k().gen.anyRepl&rbDrawMore != 0 {
		s.cfgx |= cfgxDrawMore
	}
	if s.g.on && s.k().gen.anyCantDraw {
		s.cfgx |= cfgxCantDraw
	}
	s.g.replaced = NoObj // idle: the as-enters replacement checks compare against NoObj
	if cfg.NoElide {
		s.cfg |= cfgNoElide
	}
	if cfg.AutoDivide {
		s.cfg |= cfgAutoDivide
	}
	if cfg.ArrangeRestOrder {
		s.cfgx |= cfgxArrangeRest
	}
	if cfg.GorgeAltAdd {
		s.cfg |= cfgGorgeAltAdd
	}
	if cfg.GorgeMustAttack {
		s.cfg |= cfgGorgeMustAttack
	}
	if cfg.GorgeAutopaySurface {
		s.cfg |= cfgGorgeAutopay
	}
	s.offerM = cfg.OfferAll
	s.divO = cfg.OpenDivide & (1<<MaxSeats - 1)
	if cfg.AutoTrample {
		s.SetAutoTrample()
	}
	if cfg.OldTrample {
		s.divO |= divOldSole
	}
	s.SetPlanFees(cfg.PlanFees)
	s.keepM = cfg.KeepHand&15 | cfg.KeepBest<<4
	s.g.solveM = cfg.Solver&(1<<MaxSeats-1) | cfg.SacMana<<MaxSeats
	if cfg.GorgeUnpriced {
		s.cfg |= cfgGorgeUnpriced
	}
	if cfg.GorgeLowering {
		s.cfg |= cfgGorgeLowering
	}
	if cfg.Commander {
		s.cfg |= cfgCommander
	}
	if cfg.PriorityManaAsk {
		s.g.priAsk = 1
	}
	s.g.priAsk |= cfg.SacTreasure << 1
	s.divA = NoSlot
	s.mullMax = cfg.Mulligans
	s.handSmoother = cfg.HandSmoother
	s.win = -1
	s.rng = newRNG(seed)
	s.rng.rec = cfg.RecordChance
	s.g.nseat = n
}

// Terminal reports whether the game is over and the winner (-1 = draw).
func (s *State) Terminal() (bool, int8) { return s.over, s.win }

// Turn is the current turn number (1-based).
func (s *State) Turn() int { return int(s.turn) }

// Life returns player p's life total.
func (s *State) Life(p int) int { return int(s.pl[p].life) }

// Step runs the game forward to the next decision and returns it (Kind ==
// DkNone when the game is over).
func (s *State) Step() Decision {
	var d Decision
	s.StepInto(&d)
	return d
}

// StepInto is Step writing into d (no Decision copy). With elision on
// (the default), a decision with a single option is answered in place and
// counted in Skipped instead of being returned.
func (s *State) StepInto(d *Decision) {
	for {
		s.stepRaw(d, false, false)
		if s.over || s.g.stalled != 0 {
			// a capacity stall while the options were built: nothing to answer.
			// A generated table latches the stall (capFull) rather than ending
			// the game inside the build, so options built past it are not posed.
			s.stallLatched()
			d.Kind, d.N = DkNone, 0
			return
		}
		if d.N > 1 && !(s.offerM&offerTrial != 0 && s.sacCostAsked() && !DebugSacCostTwoTries) { // (a trial's are in sacCostOrder's order)
			s.sortCanonical(d)
		}
		if d.N != 1 || s.cfg&cfgNoElide != 0 {
			if d.N == 0 && d.Kind != DkNone {
				// a caller would answer it with a stale option
				panic("kernel: a decision with no options")
			}
			return
		}
		s.Skipped[d.Player]++
		s.Apply(d.Options[0])
	}
}

// StepOne is one round of StepInto's loop: it runs the game forward to the
// next decision and returns it even when elision would answer it in place.
// A caller that answers every decision Elides reports with Elide and steps
// on plays exactly the game StepInto plays (TestStepOneIsStepInto), so an
// observer of every decision -- which must see the stack and
// the forced targets between two posed decisions -- reads the elided ones
// without changing anything. StepInto itself (the hot loop's) is unchanged.
func (s *State) StepOne(d *Decision) {
	s.stepRaw(d, false, false)
	if s.over || s.g.stalled != 0 {
		s.stallLatched()
		d.Kind, d.N = DkNone, 0
		return
	}
	if d.N > 1 {
		s.sortCanonical(d)
	}
	if d.N == 0 && d.Kind != DkNone {
		panic("kernel: a decision with no options")
	}
}

// Elides reports whether StepInto would answer d, StepOne's decision, in
// place (a single option, elision on).
func (s *State) Elides(d *Decision) bool { return d.N == 1 && s.cfg&cfgNoElide == 0 }

// SetNoElide turns pass-elision off (on) for this position from here: a copy of a served game (which poses every
// decision) can search the way the engine plays unserved, with single-option decisions applied as they come.
func (s *State) SetNoElide(on bool) {
	if on {
		s.cfg |= cfgNoElide
	} else {
		s.cfg &^= cfgNoElide
	}
}

// Elide answers d as StepInto's elision does: its lone option, counted in
// Skipped.
func (s *State) Elide(d *Decision) {
	s.Skipped[d.Player]++
	s.Apply(d.Options[0])
}

// stepRaw runs the game forward to its next decision, as built: no elision,
// no canonical order. kindOnly poses a priority with the pass alone
// (posePriority); every other decision is posed whole. inPlay: a search or a
// payment steps on inside a play, which is not over yet (offerNoTaps).
func (s *State) stepRaw(d *Decision, kindOnly, inPlay bool) {
	k := s.k()
	s.filtMemoReset()
	for {
		d.N = 0
		d.Sub = ChNone
		if s.over {
			d.Kind = DkNone
			return
		}
		if k.gen != nil && s.stepGen(k, d) {
			return
		}
		switch s.ctl {
		case ctlMullDeclare:
			p := s.mullOrder[s.mullCur]
			d.Kind, d.Player = DkMulligan, p
			d.add(MakeAction(AkKeep, 0, 0, 0))
			if s.pl[p].mulls < s.mullMax {
				d.add(MakeAction(AkMulligan, 0, 0, 0))
			}
			return
		case ctlMullBottom:
			p := s.mullOrder[s.mullCur]
			d.Kind, d.Sub, d.Player = DkChoose, ChBottom, p
			pl := &s.pl[p]
			for i := 0; i < int(pl.handN); i++ {
				d.add(MakeAction(AkChoose, TCode(pl.hand[i]), 0, 0))
			}
			return
		case ctlStepBegin:
			s.beginStep(k)
		case ctlPriority:
			if k.tapMana {
				s.sacRelease() // mana_sacask.go
			}
			if k.gen != nil && k.gen.anySuspend && s.g.nmay > 0 && s.suspendAsk(k, d) {
				return // CR 702.62a: the may-cast ask of a card whose last counter went (kw_suspend.go)
			}
			// state-based actions and triggers repeat until neither has anything
			// left, and only then does a player receive priority (CR 117.5): a
			// final chapter removed for want of a legal target (CR 603.3d) leaves
			// its Saga to be sacrificed (CR 714.4)
			if s.sba(k) {
				continue
			}
			if s.g.pre.state == preReturnCost {
				continue // a swept seat's returning card parked its as-enters ask (zone_untilleavescost.go): stepGen poses it before this priority
			}
			// a Swirl-class colour-word static reads a rewritten word: stall before any
			// trigger's targets are asked or a player acts (static_colorwords.go)
			if k.anyColorWords && s.colorWordsStall(k) {
				return
			}
			// the pass queued a returning Aura's host ask (queueAskRet):
			// gorge asks it inside the pass, before the triggers and this
			// priority (stepGen poses it)
			if k.gen != nil && s.g.nask > 0 && s.g.ask[0].sl == NoSlot {
				continue
			}
			if s.npend > 0 {
				s.ctl = ctlPlaceTriggers
				continue
			}
			if s.out(s.prio) {
				s.prio = s.nextAlive(s.prio) // gorge grantPriority: a departed holder's turn passes on
			}
			d.Kind, d.Player = DkPriority, s.prio
			if k.blackTbl != 0 {
				s.posePriority(s.payTable(k, s.paysLifeForBlack(k, s.prio)), d, kindOnly)
				s.payTableDone(k)
				return
			}
			s.posePriority(k, d, kindOnly)
			return
		case ctlPlaceTriggers:
			if s.placeTriggers(k, d) {
				return
			}
		case ctlBuild:
			if s.g.solveM != 0 && s.solverBuild() {
				asked := false
				s.payLater(s.bld().e.ctrl, func() { asked = s.buildStepPaying(k, d) })
				if asked {
					if s.ctl == ctlBuild {
						s.solverAnswers(k, d)
					}
					return
				}
				continue
			}
			if s.buildStepPaying(k, d) {
				if d.Sub == ChX && s.bld().xLate && d.Kind == DkChoose {
					s.xLateOptions(k, d) // mana_xfirst.go
				} else if d.Sub == ChX && d.Kind == DkChoose && s.buildLive() && s.planFees() && k.gen != nil && s.scriptGaps(k, d.Player).any() {
					s.xLateMore(k, d) // Fiend Artisan or a convoked spell beside Bloom Tender
				}
				if s.offerM != 0 || s.planFees() {
					s.dropDeadEnds(d) // cast_offerall.go
				}
				return
			}
			if s.ctl != ctlBuild && !inPlay && s.offerM&offerTrial == 0 {
				s.offerM &^= offerNoTaps // the play is made or taken back
			}
		case ctlAttackers:
			if s.attackerOptions(k, d) {
				return
			}
		case ctlBlockers:
			if s.blockerOptions(k, d) {
				if d.Kind == DkBlockers && blkTaxOn(k) {
					s.blkTaxFilter(k, d) // combat_blocktax.go
				}
				return
			}
		case ctlResolve:
			if k.gen != nil && k.gen.ctrlSBA {
				// gorge settles control after every event: a Destroy that
				// ended an Aura's steal is seen by the ask the resolution
				// poses next, not at the state-based check after it
				s.ctrlSBA(k)
			}
			if s.resolveOptions(k, d) {
				return
			}
		case ctlLegend:
			s.legendOptions(k, d)
			return
		case ctlUmbra:
			s.umbraSBAOptions(k, d) // kw_umbraarmor.go
			return
		case ctlBand:
			s.bandOptions(k, d) // combat_band.go
			return
		case ctlEnlist:
			s.enlistOptions(k, d) // kw_enlist.go
			return
		case ctlExert:
			s.exertOptions(d) // combat_exert.go
			return
		case ctlExileOrder:
			s.exileOrderOptions(k, d)
			return
		case ctlReflectPick:
			s.reflectPickOptions(d) // mana_reflectpickask.go
			return
		case ctlTurnUpX, ctlTurnUpReveal, ctlTurnUpPick, ctlTurnUpAttach, ctlTurnUpPip:
			s.turnUpAskOptions(k, d) // face_morphpick.go
			return
		case ctlManaAsk:
			s.priManaAskOptions(k, d) // mana_priask.go
			return
		case ctlSacAsk:
			s.sacAskOptions(d) // mana_sacask.go
			return
		case ctlCmdZone0, ctlCmdZone1, ctlCmdZone2, ctlCmdZone3, ctlCmdZone4, ctlCmdZone5, ctlCmdZone6, ctlCmdZone7:
			s.askCmdZone(k, d, s.ctl-ctlCmdZone0) // CR 903.9a (zone_cmdzone.go)
			return
		case ctlDivide:
			if s.divA != NoSlot {
				if s.divRem == 0 { // an as-unblocked election ask (combat_asgngrant.go; divRem 0 marks it)
					s.electionOptions(k, d)
					return
				}
				s.divideOptions(k, d)
				return
			}
			s.damageStep(k, s.divFirst, true) // after an answer: a division or a replacement order
		case ctlCleanupDiscard:
			p := s.active
			d.Kind, d.Sub, d.Player = DkChoose, ChCleanupDiscard, p
			pl := &s.pl[p]
			for i := 0; i < int(pl.handN); i++ {
				if len(s.cold.parked) == 0 || !s.parked(pl.hand[i]) {
					d.add(MakeAction(AkChoose, TCode(pl.hand[i]), 0, 0))
				}
			}
			return
		default:
			panic("kernel: bad control state")
		}
	}
}

// posePriority adds the options of the priority d. kindOnly adds the pass
// alone, without generating the holder's other options: a search that settles
// a forked line reads only that a priority was reached (tapXNextKind), and
// building every offer there re-ran each activation's pay search per node.
func (s *State) posePriority(k *prep, d *Decision, kindOnly bool) {
	if kindOnly {
		d.add(MakeAction(AkPass, 0, 0, 0))
		return
	}
	s.pcMemoOpen(k)     // the per-decision manaPCGen memo (mana_pcmemo.go)
	s.sfmOpen(k)        // scriptFilt's (mana_sfmemo.go)
	s.priorityArm(k, d) // cast_quietseat.go: the walk, or pass for a seat the quiet proof shows can only pass
	s.pcMemoClose()
	s.sfmClose()
}

// Apply answers the last Decision with a, which must be one of its Options.
func (s *State) Apply(a Action) {
	k := s.k()
	if !s.pickKeepsOpen(k, a) {
		s.Decisions++ // gorge's answered decisions (searchapi.go pickKeepsOpen)
	}
	head, queued := s.queuedAskHead()
	s.filtMemoReset()       // after pickKeepsOpen: its census may memo against a pick it records only for the look
	s.clearPlanSacWitness() // the witness is this answer's payment alone (mana_othersac.go)
	switch s.ctl {
	case ctlMullDeclare:
		s.applyMulligan(a)
	case ctlMullBottom:
		p := s.mullOrder[s.mullCur]
		o := Obj(a.Source())
		s.detach(o)
		s.objs[o].ver++
		s.objs[o].zone = kop.ZoneLibrary
		s.pl[p].libBottom(o)
		s.mullLeft--
		if s.mullLeft == 0 {
			s.nextBottom()
		}
	case ctlPriority:
		if s.g.solveM != 0 && s.solverPlay(k, a) {
			s.heldGrantsEnd()
			if r := s.sacRec(); r != nil {
				*r = sacAskRec{}
			}
			s.payLater(s.prio, func() {
				s.applyPriority(s.payTable(k, s.paysLifeForBlack(k, s.prio)), a)
				s.payTableDone(k)
			})
			break
		}
		s.noTapsCast(k, a)        // cast_notaps.go
		if !s.sacAskBegin(k, a) { // which permanents to sacrifice for its mana (mana_sacask.go)
			s.applyPriorityPaying(k, a)
		}
	case ctlPlaceTriggers:
		s.applyTriggerOrder(k, a)
	case ctlBuild:
		if s.g.solveM != 0 && s.solverBuild() {
			if s.bld().stage == bsPay {
				s.payAnswer(a)
				break
			}
			s.payLater(s.bld().e.ctrl, func() {
				s.applyBuild(s.payTable(k, s.buildPaysLifeForBlack(k)), a)
				s.payTableDone(k)
			})
			break
		}
		x := s.xLateAnswer()
		s.applyBuild(s.payTable(k, s.buildPaysLifeForBlack(k)), a)
		if x {
			s.xLateChosen(k) // mana_xfirst.go
		}
		s.payTableDone(k)
	case ctlAttackers:
		s.applyAttack(k, a)
	case ctlBlockers:
		s.applyBlock(k, a)
	case ctlResolve:
		s.applyResolve(k, a)
		s.uncountRequeued(head, queued)
	case ctlLegend:
		s.applyLegend(k, a)
	case ctlUmbra:
		s.applyUmbraSBA(a) // kw_umbraarmor.go
	case ctlBand:
		s.applyBand(k, a) // combat_band.go
	case ctlEnlist:
		s.applyEnlist(k, a) // kw_enlist.go
	case ctlExert:
		s.applyExert(k, a) // combat_exert.go
	case ctlExileOrder:
		s.applyExileOrder(k, a)
	case ctlReflectPick:
		s.applyReflectPick(k, a) // mana_reflectpickask.go
	case ctlTurnUpX:
		s.applyTurnUpX(k, a) // face_turnfaceup.go
	case ctlTurnUpPip:
		s.applyTurnUpPip(k, a) // face_turnuppip.go
	case ctlTurnUpReveal:
		s.applyTurnUpReveal(k) // act_revealpick.go
	case ctlTurnUpPick:
		s.applyTurnUpPick(k, a) // face_morphpick.go
	case ctlTurnUpAttach:
		s.applyTurnUpAttach(k, a) // face_turnupattach.go
	case ctlManaAsk:
		s.applyPriManaAsk(k, a) // mana_priask.go
	case ctlSacAsk:
		s.applySacAsk(k, a) // mana_sacask.go
	case ctlCmdZone0, ctlCmdZone1, ctlCmdZone2, ctlCmdZone3, ctlCmdZone4, ctlCmdZone5, ctlCmdZone6, ctlCmdZone7:
		s.applyCmdZone(k, s.ctl-ctlCmdZone0, a.Mode()) // CR 903.9a (zone_cmdzone.go)
	case ctlDivide:
		if s.divRem == 0 && s.divA != NoSlot { // a division ask always carries divRem > 0: this is the as-unblocked election (combat_asgngrant.go)
			s.applyElection(a)
			return
		}
		s.applyDivide(k, a)
	case ctlCleanupDiscard:
		o := Obj(a.Source())
		s.discardLeft--
		s.discardPicks(k, []Obj{o}, parkCleanup)
		if s.discardLeft == 0 {
			// gorge takes all the picks at once and orders the replacements after
			if s.parkedWaiting() {
				s.ctl = ctlExileOrder
			} else {
				s.finishCleanup(k)
			}
		}
	case ctlGenAsk:
		s.applyGen(k, a)
		s.uncountRequeued(head, queued)
	default:
		panic("kernel: Apply with no pending decision")
	}
}

// --- mulligan (gorge engine/rules/mulligan.go) ---

func (s *State) applyMulligan(a Action) {
	p := s.mullOrder[s.mullCur]
	if a.Kind() == AkKeep {
		s.mullKept[p] = true
	} else {
		s.mullMull[p] = true
		s.pl[p].mulls++
	}
	s.nextMullDeclarer()
}

// nextMullDeclarer moves to the next un-kept seat of this pass; at the end
// of a pass every seat that mulliganed redraws (hand to the library end in
// hand order, shuffle, draw 7), then the next pass or the bottoming starts.
func (s *State) nextMullDeclarer() {
	for {
		s.mullCur++
		if s.mullCur >= s.nSeats() {
			break
		}
		if !s.mullKept[s.mullOrder[s.mullCur]] {
			return
		}
	}
	for i := 0; i < int(s.nSeats()); i++ {
		p := s.mullOrder[i]
		if !s.mullMull[p] {
			continue
		}
		s.mullMull[p] = false
		pl := &s.pl[p]
		for pl.handN > 0 {
			o := pl.hand[0]
			s.detach(o)
			s.objs[o].of &^= ofInHand
			s.objs[o].ver++
			s.objs[o].zone = kop.ZoneLibrary
			pl.libBottom(o)
		}
		s.shuffleOpening(p)
		for j := 0; j < openingHand; j++ {
			s.draw(p)
		}
		if s.over {
			return
		}
	}
	for i := 0; i < int(s.nSeats()); i++ {
		if !s.mullKept[s.mullOrder[i]] {
			s.mullCur = uint8(i)
			s.ctl = ctlMullDeclare
			return
		}
	}
	s.mullCur = 255
	s.nextBottom()
}

// nextBottom poses each seat's bottoming (one pick per card owed).
func (s *State) nextBottom() {
	for {
		s.mullCur++
		if s.mullCur >= s.nSeats() {
			s.g.exBase = s.startPl
			s.beginTurn(s.startPl)
			return
		}
		p := s.mullOrder[s.mullCur]
		n := s.pl[p].mulls
		if !s.duel() && n > 0 {
			n-- // CR 103.5c: a multiplayer game's first mulligan is free (gorge freeMulligans)
		}
		if n > s.pl[p].handN {
			n = s.pl[p].handN
		}
		if n > 0 {
			s.mullLeft = n
			s.ctl = ctlMullBottom
			return
		}
	}
}
