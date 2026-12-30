//go:build !exp297

package botlist

import (
	"errors"

	"github.com/adams-shaun/gorge/organic"
)

func bundle297(*organic.ArenaConfig) error {
	return errors.New("bundle=1 (a10) needs an arena engine whose ArenaConfig has LookExt")
}
