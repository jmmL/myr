package kgen

import "strings"

// handMoveEachOpp lowers a hand move whose owners are each opponent
// (DefinedPlayer$ Player.Other / Player.Opponent / Opponent: Hunted Wumpus).
// The kernel's RepeatEach over the owners (as repeatEachPlayers emits it)
// runs the one-owner ChooseMove with the repeated player as its owner
// (RefEach), the shape Worlds Within Worlds lowers to, in gorge's order
// (handMoveOwnersWalk). A move onto the battlefield is handMoveTogether's.
// For the other destinations only the plain riders lower: a remembered set, a
// chooser other than the owner, a counted take or an attacking entry refuses.
func (lc *lowerCtx) handMoveEachOpp(in lInstr, counted bool) error {
	if in.C == zBattlefield {
		return lc.handMoveTogether(in, counted)
	}
	who := in.Obj.Kind // rEachOpp, or rEachPlayer for DefinedPlayer$ Player
	if counted {
		return refuse("hand move of each opponent over a counted take")
	}
	for _, fl := range strings.Split(in.CS, "|") {
		switch fl {
		case "from=Hand", "Tapped", "Mandatory", "Confirm":
		default:
			return refuse("hand move of each opponent with %s", fl)
		}
	}
	at := len(lc.ab.Prog)
	lc.emit(lInstr{Op: "RepeatEach", Obj: lRef{Kind: who}})
	in.Obj = lRef{Kind: rEach}
	lc.emit(in)
	lc.ab.Prog[at].Skip = len(lc.ab.Prog) - at - 1
	return nil
}

// handMoveTogether lowers that move onto the battlefield, where the owners
// choose in turn order and the chosen cards then all move at the same time
// (CR 101.4, 614.12, 603.6a; gorge handMoveOwnersWalk). Each pick only
// remembers its card, still in the hand; one Return of the remembered cards
// then moves them as one entry batch (dirac returnRemembered), with its
// as-enters asks, an Aura's included. The remembered set carries the picks,
// so nothing else in the resolution may use it: without RememberChanged$ the
// card must have no other reader or writer, and it is cleared afterwards.
func (lc *lowerCtx) handMoveTogether(in lInstr, counted bool) error {
	if counted {
		return refuse("hand move of each player over a counted take")
	}
	pick, move := []string{}, []string{"from=Hand"}
	keep := false
	for _, fl := range strings.Split(in.CS, "|") {
		switch fl {
		case "from=Hand", "Mandatory", "Confirm":
			pick = append(pick, fl)
		case "Remember":
			keep = true
		case "Tapped":
			move = append(move, fl)
		case "AuraEntry": // the Return asks for an Aura's host itself
		default:
			return refuse("hand move of each player with %s", fl)
		}
	}
	for _, prior := range lc.ab.Prog {
		if strings.Contains(prior.CS, "Remember") {
			return refuse("hand move of each player beside another remembered set")
		}
	}
	if !keep {
		for _, sv := range lc.face.SVars {
			if strings.Contains(sv, "Remember") {
				return refuse("hand move of each player beside another remembered set")
			}
		}
	}
	at := len(lc.ab.Prog)
	lc.emit(lInstr{Op: "RepeatEach", Obj: lRef{Kind: in.Obj.Kind}})
	in.Obj, in.C, in.CS = lRef{Kind: rEach}, zNone, strings.Join(append(pick, "Remember"), "|")
	lc.emit(in)
	lc.ab.Prog[at].Skip = len(lc.ab.Prog) - at - 1
	lc.emit(lInstr{Op: "Return", Obj: lRef{Kind: rRemembered}, C: zBattlefield, CS: strings.Join(move, "|")})
	if keep {
		lc.ownHandPicks = lc.ab // the remembered set is exactly these picks
	} else {
		lc.emit(lInstr{Op: "ClearRemembered"})
	}
	return nil
}

// handOwnersEachOpp reports a DefinedPlayer$ spelling that names every
// opponent as the hand owners (gorge definedSpecOpponent). Spawner>
// TriggeredTarget also lowers to the opponent ref but names one player, the
// damaged one (Biting-Palm Ninja), and keeps its one-owner move.
func handOwnersEachOpp(dp string) bool {
	switch strings.TrimSpace(dp) {
	case "Player.Other", "Player.Opponent", "Opponent":
		return true
	}
	return false
}

// handOwnersEachPlayer: DefinedPlayer$ Player names every player as the hand
// owners (Kynaios and Tiro of Meletis, Sadistic Augermage, Mind Swords):
// both engines walk them in turn order from the active player (CR 101.4),
// each the chooser of their own pick (handMoveEachOpp).
func handOwnersEachPlayer(dp string) bool {
	return strings.TrimSpace(dp) == "Player"
}
