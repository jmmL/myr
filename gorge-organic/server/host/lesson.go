package host

import (
	"fmt"
	"slices"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/server/protocol"
)

// FinishedGame is a game that is over, with all it takes to play it again. It
// holds every hidden card, so it never leaves the server.
type FinishedGame struct {
	Engine  game.Engine
	Config  game.Config
	Intents []decision.Intent
	Seat    state.PlayerID // the person's
	Policy  string         // the bot across from them
	Turn    int            // the one turn to look at, by the board's count (0: wherever the game could best have gone otherwise)
}

// LessonFinder looks for the turning point of a finished game.
type LessonFinder interface {
	// Policies are the bots whose games it can look at.
	Policies() []string
	// Ready is how long a search in g takes on this machine; it begins none.
	Ready(g FinishedGame) protocol.Lesson
	// Chances is how often game key was won from each of the person's turns, as far as that is counted. A search goes first.
	Chances(key string, g FinishedGame) protocol.Lesson
	// Lesson is how the search in game key stands; the first call begins it.
	Lesson(key string, g FinishedGame) protocol.Lesson
	// Harder lets a search go on that has found nothing so far and says there is more to look at.
	Harder(key string)
	// Leave stops the search in game key, and the playing out of what it found: nobody waits for it any more.
	Leave(key string)
}

// FinishedGame is match k of table id for the person in seat player: a game of
// two that is over, against a bot, that they did not win. Anything else is refused.
func (r *Registry) FinishedGame(id TableID, k int, player state.PlayerID) (FinishedGame, error) {
	t, m, err := r.lookup(id, k)
	if err != nil {
		return FinishedGame{}, err
	}
	m.mu.RLock()
	defer m.mu.RUnlock()
	switch {
	case m.state != protocol.MatchFinished || m.g == nil || m.engine == nil:
		return FinishedGame{}, fmt.Errorf("%w: match %d is not finished", ErrNoLesson, k)
	case len(m.seats) != 2 || !slices.Equal(t.cfg.Humans, []int{int(player)}):
		return FinishedGame{}, fmt.Errorf("%w: not a game of one person against a bot", ErrNoLesson)
	case m.winner == nil || state.PlayerID(*m.winner) == player:
		return FinishedGame{}, fmt.Errorf("%w: match %d was not lost", ErrNoLesson, k)
	}
	return FinishedGame{Engine: m.engine, Config: m.gc, Intents: slices.Clone(m.g.Log().Intents), Seat: player, Policy: t.cfg.BotPolicy}, nil
}
