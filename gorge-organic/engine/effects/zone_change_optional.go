package effects

import (
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
)

// changeZoneOptionalConfirm is the known-origin ChangeZone's Optional$
// confirmation (CR 603.5, 608.2d; Forge's changeKnownOriginResolve
// `if (optional && !chooser.confirmAction(...)) continue`). Each object the
// move loop would move is offered to the chooser -- Chooser$'s first player,
// else the resolving controller -- as a yes/no; a decline drops that object
// only and the chained SubAbility$ still runs (Resolve owns the chain). With no
// answer (no host) "may" plays as "do", the hand walker's fallback, so a
// no-host replay is unchanged. The hand, hidden-pick and search walkers pose
// their own confirmations before reaching the object path.
func changeZoneOptionalConfirm(h Host, c *Ctx, cz *ChangeZoneParams, targets []state.Target, to state.Zone, originAll bool) []state.Target {
	chooser := c.Controller
	if cz.Chooser != "" {
		if p, ok := chooserPlayer(h, c, cz.Chooser); ok {
			chooser = p
		}
	}
	moves := func(t state.Target) bool {
		o := h.Game().Obj(t.Obj)
		return !t.IsPlayer && o != nil && !changeZoneMoveSkipFor(h, c, cz, o, to, originAll) && !changeZoneSourceGone(h, c, cz, o)
	}
	if definedSpecCodes.Code(cz.Defined) == definedSpecExiledWith {
		return exiledCardsConfirm(h, c, cz, chooser, targets, to, moves)
	}
	kept := make([]state.Target, 0, len(targets))
	for _, t := range targets {
		if !moves(t) || confirmMove(h, c, cz, chooser, t.Obj, objName(h.Game(), t.Obj), to) {
			kept = append(kept, t)
		}
	}
	return kept
}

// exiledCardsConfirm is changeZoneOptionalConfirm for Defined$ ExiledWith, "you may
// put the exiled card onto the battlefield". When its source has exiled several, "the
// exiled card" names them all (CR 607.3), so the chooser takes the action on every
// card or on none: The Creation of Avacyn with three exiled cards puts all the
// permanent cards among them onto the battlefield, or leaves them all to the next
// instruction.
func exiledCardsConfirm(h Host, c *Ctx, cz *ChangeZoneParams, chooser state.PlayerID, targets []state.Target, to state.Zone, moves func(state.Target) bool) []state.Target {
	var names []string
	var first state.ObjID
	for _, t := range targets {
		if moves(t) {
			if len(names) == 0 {
				first = t.Obj
			}
			names = append(names, objName(h.Game(), t.Obj))
		}
	}
	if len(names) == 0 || confirmMove(h, c, cz, chooser, first, strings.Join(names, ", "), to) {
		return targets
	}
	return slices.DeleteFunc(slices.Clone(targets), moves)
}

// confirmMove asks chooser whether to move what, which obj is (the first of).
func confirmMove(h Host, c *Ctx, cz *ChangeZoneParams, chooser state.PlayerID, obj state.ObjID, what string, to state.Zone) bool {
	prompt := cz.OptionalPrompt
	if prompt == "" {
		prompt = "Move " + what + " to " + to.String() + "?"
	}
	ans, ok := AskTape(h, &decision.Decision{Player: chooser, Kind: decision.KChoose, Min: 1, Max: 1,
		Source: c.Source, ResumeKind: "changezone_optional", ResumeTarget: int(obj),
		Prompt: prompt,
		Options: []decision.Option{
			{Index: 0, Kind: "yes", Label: "Yes", Player: chooser},
			{Index: 1, Kind: "no", Label: "No", Player: chooser},
		}})
	return !ok || tapeAnswerYes(ans)
}
