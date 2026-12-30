package oracle

import "github.com/adams-shaun/gorge/dirac"

// playerCounterModes is the kernel's mode for a player's counter kind in the
// counter-kind pick (Etched Slith against an opponent with energy and experience).
var playerCounterModes = map[string]uint8{
	"ENERGY": dirac.PlrCtrEnergy, "POISON": dirac.PlrCtrPoison, "Experience": dirac.PlrCtrExperience,
}
