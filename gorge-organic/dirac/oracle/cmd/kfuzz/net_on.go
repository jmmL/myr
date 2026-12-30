//go:build netseats

package main

import (
	"fmt"
	"path/filepath"

	"github.com/adams-shaun/gorge/dirac/oracle"
	"github.com/adams-shaun/gorge/organic"
)

// netSeats is -net: the network's own choices for both seats.
func netSeats(net, compat, set, decks, cards string) (oracle.ChooserFor, error) {
	files, _ := filepath.Glob(filepath.Join(decks, "*.json"))
	if len(files) == 0 {
		return nil, fmt.Errorf("-net needs deck files in %s", decks)
	}
	s, err := organic.NewNetSeats(net, organic.ArenaConfig{Set: set, CardsCompat: compat, PlCtr: true, Deck: files[0], CardsDir: cards})
	if err != nil {
		return nil, err
	}
	return s.Start, nil
}
