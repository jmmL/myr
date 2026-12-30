package decision

import (
	"strconv"
	"strings"
)

// KickRouteAlt spells, in Option.KickRoute, the empty Mode of an ordinary cast
// at one of its alternative costs (AltCostIndex 1 and up).
const KickRouteAlt = "alt"

// KickRouteOf is the KickRoute of a kicked cast that pays its kicker on top of
// the cast base describes: base's Mode, with ":N" for its AltCostIndex N.
func KickRouteOf(base *Option) string {
	mode := base.Mode
	if mode == "" {
		mode = KickRouteAlt
	}
	if base.AltCostIndex > 0 {
		return mode + ":" + strconv.Itoa(base.AltCostIndex)
	}
	return mode
}

// FaceMode reports whether mode casts a card by a choice of characteristics
// (its Adventure, CR 715.3; prototyped, CR 718.3) that can be made however the
// card is cast. Such a cast through another way of casting has that way as its
// KickRoute, as a kicked one does.
func FaceMode(mode string) bool { return mode == "adventure_alt" || mode == "prototype" }

// KickBase splits an option with a KickRoute into the option of the cast it is
// made on top of and its own mode, a kicked one or a FaceMode. Any other option
// is its own base, with kick "".
func KickBase(o Option) (base Option, kick string) {
	if o.KickRoute == "" {
		return o, ""
	}
	kick, base = o.Mode, o
	mode, index, _ := strings.Cut(o.KickRoute, ":")
	if mode == KickRouteAlt {
		mode = ""
	}
	base.Mode, base.KickRoute = mode, ""
	base.AltCostIndex, _ = strconv.Atoi(index)
	return base, kick
}
