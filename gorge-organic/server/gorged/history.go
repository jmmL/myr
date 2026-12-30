package gorged

import (
	"log"

	"github.com/adams-shaun/gorge/server/history"
)

// setNames are the page's names of the card sets that have another one here.
var setNames = map[string]string{"fdnblbmh3": "mh3"}

// began notes in the history who began a game and what plays in it. Without a note the game stays out of the history, so
// a failure is told and the game goes on. The decks' card set goes before the bot's.
func (c config) began(table, by, policy string, decks []string, botSet string) {
	if c.games == nil || by == "" {
		return
	}
	var m history.Made
	if c.ext.Made != nil {
		m = c.ext.Made(policy)
	}
	for _, d := range decks[:min(2, len(decks))] { // the two that are dealt; one from the person has no known set
		if m.Set == "" {
			m.Set = c.deckSets[d]
		}
	}
	if m.Set == "" {
		m.Set = botSet
	}
	if n := setNames[m.Set]; n != "" {
		m.Set = n
	}
	if err := c.games.Began(table, by, m); err != nil {
		log.Printf("history: %s: %v", table, err)
	}
}
