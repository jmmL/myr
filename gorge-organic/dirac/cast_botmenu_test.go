package dirac

import "testing"

// TestBotMenuIsTheBotsSettings: whatever a state was made with, BotMenu gives
// it every setting of the trained bots (PlayAllConfig with KeepHand), so a new
// setting of PlayConfig cannot be left out of the menu check unseen.
func TestBotMenuIsTheBotsSettings(t *testing.T) {
	bot := PlayAllConfig()
	bot.KeepHand = 1<<MaxSeats - 1
	bot.NoElide = true
	want := newScen(t, bot).s
	for name, cfg := range map[string]Config{"full": LockstepConfig(SurfaceFull), "autopay": LockstepConfig(SurfaceAutopay)} {
		s := newScen(t, cfg).s
		s.BotMenu()
		if s.cfg != want.cfg || s.offerM != want.offerM || s.keepM != want.keepM || s.planFees() != want.planFees() {
			t.Errorf("%s: cfg %b, offers %b, keeps %b, plans fees %v; the bots play with cfg %b, offers %b, keeps %b, plans fees %v", name,
				s.cfg, s.offerM, s.keepM, s.planFees(), want.cfg, want.offerM, want.keepM, want.planFees())
		}
		s.PlainMenu()
		if s.planFees() {
			t.Errorf("%s: the lockstep's own payments plan no fees", name)
		}
	}
}
