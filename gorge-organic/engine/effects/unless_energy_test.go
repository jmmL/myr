package effects

import "testing"

func TestUnlessPayEnergy(t *testing.T) {
	cases := []struct {
		cost string
		want string
	}{
		{"PayEnergy<2>", "Pay 2 energy"},
		{"1 PayEnergy<2>", "Pay 1 and 2 energy"},
		{"PayLife<2>", "Pay 2 life"},
	}
	for _, tc := range cases {
		got := UnlessPayPhrase(tc.cost)
		if got != tc.want {
			t.Errorf("UnlessPayPhrase(%q) = %q, want %q", tc.cost, got, tc.want)
		}
	}
}
