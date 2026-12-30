package kgen

import (
	"strings"

	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/engine/cards"
)

func init() {
	instrOp("NotePlayer", (*instrCtx).opNotePlayer) // kop.ExtNotePlayer (dirac/act_noteplayers.go)
	opsEntries = append(opsEntries,
		opsDoc{"ext:NotePlayer", "OpExt ExtNotePlayer (C kop.NoteSeat / NoteClear / NoteExileHand)",
			"Player notes: \"each player may ...\" asked of every player first and carried out for all who accepted (gorge DB$ Pump NoteCards$ Self | NoteCardsFor$ <label> in a GenericChoice branch, Defined$ Player.NotedFor<label> after it, ClearNotedCardsFor$ <label> last). NoteSeat notes the player an OpRepeatEachPlayer binds, NoteClear forgets all, NoteExileHand exiles the bound player's hand and remembers the cards. One label per card. Wheel of Potential. dirac/act_noteplayers.go."},
		opsDoc{"ref:NotedPlayers", "RefNotedPlayers",
			"An OpRepeatEachPlayer set: the living players the resolution has noted, the controller first."})
}

func (ic *instrCtx) opNotePlayer() error {
	ic.ki.Op, ic.ki.A, ic.ki.C = kop.OpExt, kop.Const(int(kop.ExtNotePlayer)), int16(ic.in.C)
	return nil
}

const notedFor = "Player.NotedFor"

// notePlayers lowers the nodes that write, read and clear a player note, and
// reports whether sa was one:
//
//   - Pump NoteCards$ Self | NoteCardsFor$ <label> | Defined$ Remembered in a
//     branch of an each-player GenericChoice (the chooser is Remembered);
//   - Draw and "exile your hand" (ChangeZoneAll Origin$ Hand | Destination$
//     Exile | RememberChanged$ True) with Defined$ Player.NotedFor<label>, each
//     a loop over the noted players;
//   - Pump ClearNotedCardsFor$ <label> | Defined$ Player.
//
// The kernel keeps one bit per seat, so a card with two labels refuses, as does
// every other use of a note.
func (lc *lowerCtx) notePlayers(sa *cards.SA, ps *params) (bool, error) {
	label, reads := strings.CutPrefix(ps.peek("Defined"), notedFor)
	if reads {
		if err := lc.noteLabel(label); err != nil {
			return true, err
		}
		return true, lc.notedPlayersDo(sa, ps)
	}
	if sa.API != "Pump" {
		return false, nil
	}
	op := kop.NoteSeat
	if l := ps.peek("NoteCardsFor"); l != "" && ps.peek("NoteCards") == "Self" && ps.peek("Defined") == "Remembered" && lc.chooserLoop > 0 {
		label = l
	} else if l := ps.peek("ClearNotedCardsFor"); l != "" && ps.peek("Defined") == "Player" {
		label, op = l, kop.NoteClear
	} else {
		return false, nil
	}
	if err := lc.noteLabel(label); err != nil {
		return true, err
	}
	ps.consume("Defined", "NoteCards", "NoteCardsFor", "ClearNotedCardsFor", "SpellDescription", "StackDescription")
	if left := ps.unread(); len(left) > 0 {
		return true, refuse("player note with unread params %v", left)
	}
	lc.emit(lInstr{Op: "NotePlayer", C: op})
	return true, nil
}

// noteLabel holds the card to one note label.
func (lc *lowerCtx) noteLabel(l string) error {
	if strings.ContainsAny(l, ",+.") || l == "" || lc.notedAs != "" && lc.notedAs != l {
		return refuse("player note label %q", l)
	}
	lc.notedAs = l
	return nil
}

// notedPlayersDo lowers a node each noted player carries out.
func (lc *lowerCtx) notedPlayersDo(sa *cards.SA, ps *params) error {
	at := len(lc.ab.Prog)
	each := lRef{Kind: rEach}
	switch sa.API {
	case "Draw":
		n, err := lc.amount(ps, "NumCards", 1)
		if err != nil {
			return err
		}
		lc.emit(lInstr{Op: "RepeatEach", Obj: lRef{Kind: rNotedPlayers}, Skip: 1})
		lc.emit(lInstr{Op: "Draw", Obj: each, A: n})
	case "ChangeZoneAll":
		if ps.str("Origin") != "Hand" || ps.str("Destination") != "Exile" || !ps.is("RememberChanged", "True") {
			return refuse("ChangeZoneAll over noted players: only an exiled, remembered hand")
		}
		lc.emit(lInstr{Op: "RepeatEach", Obj: lRef{Kind: rNotedPlayers}, Skip: 1})
		lc.emit(lInstr{Op: "NotePlayer", C: kop.NoteExileHand, Note: "exile that player's hand, remembered"})
	default:
		return refuse("%s over noted players", sa.API)
	}
	ps.consume("Defined", "SpellDescription", "StackDescription")
	if left := ps.unread(); len(left) > 0 {
		lc.ab.Prog = lc.ab.Prog[:at]
		return refuse("%s over noted players with unread params %v", sa.API, left)
	}
	return nil
}

// ownRememberedGrant reports an Effect whose one may-play static covers the
// remembered cards its controller owns (RememberObjects$ Remembered.YouOwn over
// Affected$ Card.YouOwn+IsRemembered; Wheel of Potential).
func (lc *lowerCtx) ownRememberedGrant(ps *params, s cards.Static) bool {
	aff := strings.TrimSpace(s.Params["Affected"])
	return ps.str("RememberObjects") == "Remembered.YouOwn" && s.Mode == "Continuous" &&
		strings.TrimSpace(s.Params["MayPlay"]) == "True" && strings.TrimSpace(s.Params["AffectedZone"]) == "Exile" &&
		(aff == "Card.YouOwn+IsRemembered" || aff == "Card.IsRemembered+YouOwn")
}
