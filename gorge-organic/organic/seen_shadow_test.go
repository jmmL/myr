package organic

import (
	"os"
	"testing"
)

// TestSeenWorldsShadow (exp 193, diagnostic; runs only with SEEN_ORGW=<an .orgw export>, e.g. the crowned a6): the
// crowned settings (play-out search, 144 per candidate with the stop rule z 2 / eq 0.005 / step 8, tau 0.0067, turns
// 2, depth 40, cap 16, closed-list opponent) play 4 sample-deck games with seen-card worlds, and
// two second opinions re-search every searched move: the old worlds (same worlds otherwise) and the new worlds with
// other worlds (salt 1: the search's own noise floor). Old minus floor is how much the worlds fix changes play.
func TestSeenWorldsShadow(t *testing.T) {
	orgw := os.Getenv("SEEN_ORGW")
	if orgw == "" {
		t.Skip("SEEN_ORGW not set")
	}
	// no hidden-state check on every leaf (runPlayoutEnv's leafHook): the measurement only needs the choices
	st, _, _ := runPlayoutEnv(t, false, func(c *Config) {
		c.GoNet = []string{orgw, orgw}
		c.Playout, c.PlayoutTurns, c.PlayoutDepth, c.PlayoutTau, c.PlayoutCap = 144, 2, 40, 0.0067, 16
		c.PlayoutStopZ, c.PlayoutStopEq, c.PlayoutStopStep = 2, 0.005, 8
		c.OppBelief = 28366
		c.SeenWorlds = true // exp 245: off by default
		c.Shadow = []ShadowCfg{{OldWorlds: true}, {Salt: 1}}
	}, func(e *Env) { e.leafHook = nil })
	for k, name := range []string{"old worlds", "new worlds, other deal (noise floor)"} {
		var n, d int64
		for c := range st.ShDec[k] {
			n += st.ShDec[k][c]
			d += st.ShDiff[k][c]
		}
		t.Logf("%s: %d of %d searched moves differ (by kind land/combat/cast/other %v of %v)", name, d, n, st.ShDiff[k], st.ShDec[k])
	}
	t.Logf("play-outs %d, misses %d, seen cards kept %d (overwritten %d)", st.PoPlayouts, st.PoMiss, st.PoSeenKept, st.PoSeenOverwrite)
}
