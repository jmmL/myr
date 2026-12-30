package host

import (
	"context"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/game"
)

// GameSeat is a bot seat that answers from a fork of the running game rather than a View: a seat that plays the
// engine's own steps (the a-line bots on dirac, gorge-organic/organic/aline). The fork is the whole game, hidden cards
// included, so the seat itself must read only its own player's view of it (the a-line encoder does, and its search
// deals the opponent's hidden cards from a closed list). The host forks under the match lock and calls DecideGame
// outside it; the seat may play the fork freely, since nothing else reads it.
type GameSeat interface {
	DecideGame(ctx context.Context, g game.Game, d decision.Decision) (decision.Intent, error)
}
