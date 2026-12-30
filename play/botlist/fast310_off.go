//go:build !exp310

package botlist

import (
	"errors"

	"github.com/adams-shaun/gorge/organic"
)

func fast310(*organic.ArenaConfig) error {
	return errors.New("fast=1 needs an arena engine with exp 310's and 279's switches (ArenaConfig FairShare)")
}

func asPlayed(*organic.ArenaConfig) error {
	return errors.New("asplayed=1 needs an arena engine whose ArenaConfig has UnbiasedDeal, SeenWorlds and StallSkip")
}
