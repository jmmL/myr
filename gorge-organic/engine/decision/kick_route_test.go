package decision

import "testing"

func TestKickRouteNamesTheBaseCast(t *testing.T) {
	for _, base := range []Option{
		{Mode: "mayplay"}, {Mode: "mayplay", AltCostIndex: 2}, {Mode: "flashback"}, {Mode: "retrace"}, {AltCostIndex: 1},
	} {
		o := base
		o.Mode, o.AltCostIndex, o.KickRoute = "kicked", 0, KickRouteOf(&base)
		got, kick := KickBase(o)
		if kick != "kicked" || got.Mode != base.Mode || got.AltCostIndex != base.AltCostIndex || got.KickRoute != "" {
			t.Errorf("KickBase(route %q) = mode %q alt %d kick %q, want mode %q alt %d", o.KickRoute, got.Mode, got.AltCostIndex, kick, base.Mode, base.AltCostIndex)
		}
	}
	if got, kick := KickBase(Option{Mode: "kicked"}); kick != "" || got.Mode != "kicked" {
		t.Errorf("the kicked cast from hand split into %q over %q", kick, got.Mode)
	}
}
