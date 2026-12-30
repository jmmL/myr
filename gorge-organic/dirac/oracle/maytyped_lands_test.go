package oracle

import "testing"

// TestMayTypedFromLandsLockstep casts a card that two of Muldrotha's
// permissions cover from untapped lands: gorge must spend the permission the
// chosen play names (payexec.Play.MayPlayPerm), so the engines agree on what
// stays castable. Under Weftwalking the free cast is one play a permission too.
func TestMayTypedFromLandsLockstep(t *testing.T) {
	const M = "Muldrotha, the Gravetide"
	lands := append(append([]string{}, fiveLands...), fiveLands...)
	with := func(a ...string) []string { return append(a, lands...) }
	for _, b := range []altCastBoard{
		{name: "artifact creature", bf: with(M), grave: []string{"Bronze Sable", "Grizzly Bears", "Sol Ring"}},
		{name: "bestow", bf: with(M), grave: []string{"Nyxborn Rollicker", "Grizzly Bears", "Glorious Anthem"}},
		{name: "kicker", bf: with(M), grave: []string{"Skyclave Sentinel", "Grizzly Bears", "Sol Ring"}},
		{name: "free", bf: with(M, "Weftwalking"), grave: []string{"Bronze Sable", "Grizzly Bears", "Sol Ring"}},
		{name: "alternative cost", bf: with(M, "Primal Prayers"), energy: 4, grave: []string{"Bronze Sable", "Grizzly Bears", "Sol Ring"}},
		{name: "two hosts", bf: with("Karador, Ghost Chieftain", M), grave: []string{"Grizzly Bears", "Runeclaw Bear"}},
	} {
		t.Run(b.name, func(t *testing.T) {
			casts, errs := altCastRun(t, b, Config{})
			if len(casts) == 0 {
				t.Error("no cast played")
			}
			for _, e := range errs {
				t.Error(e)
			}
		})
	}
}
