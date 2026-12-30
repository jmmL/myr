package organic

import (
	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// optionReferences decodes card and player pointers for the
// acting player. In the kernel, zero is both a real object index and a
// placeholder in unused fields. Casting modes and trigger/pick ordinals
// are not entity pointers.
func optionReferences(d *dirac.Decision, a dirac.Action) (src, tgt dirac.TCode) {
	src, tgt = dirac.NoTarget, dirac.NoTarget
	switch a.Kind() {
	case dirac.AkPass, dirac.AkDone, dirac.AkKeep, dirac.AkMulligan, dirac.AkMode:
	case dirac.AkTarget:
		tgt = a.Target()
	case dirac.AkAttack, dirac.AkBlock:
		src, tgt = a.Source(), a.Target()
	case dirac.AkActivate:
		src = a.Source()
		if a.Mode()&0x80 != 0 {
			tgt = a.Target()
		}
	case dirac.AkChoose:
		if choiceHasObjectSource(d.Sub, a.Mode()) {
			src = a.Source()
		}
	case dirac.AkPlayLand, dirac.AkCast, dirac.AkOrder, dirac.AkTurnFaceUp,
		dirac.AkPlot, dirac.AkUnlock, dirac.AkCastCasualty, dirac.AkSneak,
		dirac.AkBestow, dirac.AkWebSling, dirac.AkMayFlash, dirac.AkCastConspire, dirac.AkMutate:
		src = a.Source()
	}
	return
}

// These FDN menus explicitly identify a card or permanent. Unknown and
// scalar choices have no encoded object. The engine menu itself is unchanged.
func choiceHasObjectSource(kind dirac.ChoiceKind, mode uint8) bool {
	switch kind {
	case dirac.ChBottom, dirac.ChScry, dirac.ChSurveil, dirac.ChArrange,
		dirac.ChCostDiscard, dirac.ChCostSacrifice, dirac.ChCostTap, dirac.ChDiscard,
		dirac.ChSacrifice, dirac.ChLegend, dirac.ChDivide, dirac.ChCleanupDiscard,
		dirac.ChCostSubCtr, dirac.ChCostBlight, dirac.ChCommanderZone, dirac.ChVoteCard,
		dirac.ChDrawUpto, dirac.ChAsUnblocked, dirac.ChMoveCounterAny, dirac.ChMoveCounterKind,
		dirac.ChGenPayPick, dirac.ChGenSearch, dirac.ChGenDig, dirac.ChGenPileSplit,
		dirac.ChGenChooseEach, dirac.ChGenCastFree, dirac.ChGenChooseCard,
		dirac.ChGenDivide, dirac.ChGenLeyline, dirac.ChGenHiddenPick, dirac.ChGenHandMove,
		dirac.ChGenResTarget, dirac.ChGenReplOrder, dirac.ChGenEnchant, dirac.ChCastDivide,
		dirac.ChCostExile, dirac.ChGenPayReturn, dirac.ChCostReturn, dirac.ChGenClone,
		dirac.ChGenReveal, dirac.ChGenTapOrUntap, dirac.ChGenExplore, dirac.ChGenBolster,
		dirac.ChGenProlif, dirac.ChGenConvoke, dirac.ChGenManifestDread, dirac.ChGenPayTap,
		dirac.ChGenCasualty, dirac.ChGenPayExile, dirac.ChGenImprint, dirac.ChGenClash,
		dirac.ChGenKeepTapped, dirac.ChGenCopyPick, dirac.ChGenRingBearer, dirac.ChRoomDoor:
		return true
	case dirac.ChGenPeekReveal, dirac.ChBand, dirac.ChEnlist, dirac.ChExert,
		dirac.ChGenTokCopy, dirac.ChCostForage:
		return mode != 0
	}
	return false
}

// An explicitly named card in a hidden zone is emitted only for a menu
// that shows that card to its chooser. Ordinary cast, target, combat and
// priority options cannot reveal an unrelated hand or library card.
func choiceShowsHiddenObject(d *dirac.Decision, a dirac.Action, o *dirac.ProjObj) bool {
	if a.Kind() != dirac.AkChoose {
		return false
	}
	switch o.Zone {
	case kop.ZoneLibrary:
		switch d.Sub {
		case dirac.ChScry, dirac.ChSurveil, dirac.ChArrange, dirac.ChGenSearch, dirac.ChGenDig,
			dirac.ChGenPeekReveal, dirac.ChGenExplore, dirac.ChGenManifestDread, dirac.ChGenClash,
			dirac.ChGenCastFree, dirac.ChGenPileSplit:
			return true
		}
	case kop.ZoneHand:
		switch d.Sub {
		case dirac.ChDiscard, dirac.ChGenSearch, dirac.ChGenReveal, dirac.ChGenHandMove:
			return true
		}
	case kop.ZoneExile:
		// A face-down card in someone else's exile stays unnamed even when
		// its object is a legal choice.
		return false
	default:
		// A public command zone or a chooser's sideboard can be offered.
		return o.Zone == kop.ZoneCommand || o.Zone == kop.ZoneSideboard && o.Owner == d.Player
	}
	return false
}

// NoteSeen (exp 193) marks in the real game what decision d shows its chooser: each hidden card an option names
// under the encoder's own rule (choiceShowsHiddenObject), and a hand revealed to the chooser. Search worlds then keep
// those cards where they lie (dirac State.Known; search Options.KeepSeen turns it on). It changes no rule and no
// observation.
func NoteSeen(s *dirac.State, d *dirac.Decision) {
	if d.Kind == dirac.DkNone {
		return
	}
	me := d.Player
	for q := uint8(0); q < s.NumSeats(); q++ {
		if q != me && s.HandRevealed(q, me) {
			for _, o := range s.HandObjs(q) {
				s.MarkSeen(o, me)
			}
		}
	}
	if d.Kind != dirac.DkChoose {
		return
	}
	for _, a := range d.Options[:d.N] {
		src, tgt := optionReferences(d, a)
		for _, c := range [...]dirac.TCode{src, tgt} {
			if int(c) >= dirac.MaxObj {
				continue
			}
			o := dirac.Obj(c)
			z := s.ObjZone(o)
			if z != kop.ZoneLibrary && (z != kop.ZoneHand || s.ObjOwner(o) == me) {
				continue
			}
			po := dirac.ProjObj{Zone: z, Owner: s.ObjOwner(o)}
			if choiceShowsHiddenObject(d, a, &po) {
				s.MarkSeen(o, me)
			}
		}
	}
}
