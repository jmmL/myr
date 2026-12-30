//go:build !netseats

package main

import (
	"errors"

	"github.com/adams-shaun/gorge/dirac/oracle"
)

// netSeats is -net. The network's C code takes minutes to compile, so only a
// build with -tags netseats has it.
func netSeats(net, compat, set, decks, cards string) (oracle.ChooserFor, error) {
	return nil, errors.New("-net needs kfuzz built with -tags netseats")
}
