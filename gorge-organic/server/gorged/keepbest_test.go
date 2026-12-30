package gorged

import (
	"encoding/json"
	"net/http"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/server/host/httpapi"
	"github.com/adams-shaun/gorge/server/protocol"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// TestHumanKeepBest: -human-keep-best sets the payment rule of the people's seats and -human-tap-mana offers them their taps, never a
// bot's, and the match's record names those seats, since a replay needs them.
func TestHumanKeepBest(t *testing.T) {
	for _, c := range []struct {
		on     bool
		humans int
		want   uint8
	}{{false, 1, 0}, {true, 1, 1}, {true, 2, 3}} {
		dir := t.TempDir()
		url, cancel, done := startServe(t, config{
			engine: adapter.Name, diracSets: "fdn", decksGiven: true, formatsRaw: "constructed", seats: 2, dir: dir,
			autoMana: true, botAutoPayMana: true, vsbot: true, vsbotSpectator: "public", humanKeepBest: c.on, humanTapMana: c.on,
			decks: setDeckDir(t, map[string]string{"a": "Stab", "b": "Stab"}),
		})
		var tables []protocol.TableInfo
		for deadline := time.Now().Add(testutil.WaitBudget); ; time.Sleep(time.Second / 40) {
			err := pollJSON(done, url+"/api/tables", &tables)
			if err == nil {
				break
			}
			if time.Now().After(deadline) {
				t.Fatal(err)
			}
		}
		code, raw := podPost(t, url, podBody(t, map[string]any{"format": "constructed", "bot_policy": "bot", "humans": c.humans}))
		var made httpapi.CreateGameResponse
		if code != http.StatusOK || json.Unmarshal(raw, &made) != nil {
			t.Fatalf("%d %s", code, raw)
		}
		var rec struct {
			Table    string `json:"table"`
			KeepBest uint8  `json:"keep_best"`
			HandTap  uint8  `json:"hand_tap"`
		}
		for deadline := time.Now().Add(testutil.WaitBudget); rec.Table == ""; time.Sleep(time.Second / 40) {
			if b, err := os.ReadFile(filepath.Join(dir, made.Table, "1.json")); err == nil {
				_ = json.Unmarshal(b, &rec) // a half-written record is read again
			}
			if time.Now().After(deadline) {
				t.Fatal("no record of the match")
			}
		}
		if rec.HandTap != c.want {
			t.Errorf("flag %v, %d people: taps offered to %b, want %b", c.on, c.humans, rec.HandTap, c.want)
		}
		if rec.KeepBest != c.want {
			t.Errorf("flag %v, %d people: seats %b, want %b", c.on, c.humans, rec.KeepBest, c.want)
		}
		cancel()
	}
}
