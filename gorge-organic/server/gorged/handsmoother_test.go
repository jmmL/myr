package gorged

import (
	"context"
	"encoding/json"
	"maps"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/server/host/httpapi"
	"github.com/adams-shaun/gorge/server/protocol"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

func TestHandSmootherFlagValidation(t *testing.T) {
	fs, def := serveFlags()
	if def.handSmoother != 0 {
		t.Fatalf("default handSmoother = %d, want 0", def.handSmoother)
	}
	if err := fs.Parse([]string{"-hand-smoother", "3"}); err != nil {
		t.Fatalf("parse -hand-smoother 3: %v", err)
	}
	if def.handSmoother != 3 {
		t.Fatalf("handSmoother = %d, want 3", def.handSmoother)
	}

	for _, bad := range []int{-1, 1, 6} {
		ln, err := net.Listen("tcp", "127.0.0.1:0")
		if err != nil {
			t.Fatalf("listen: %v", err)
		}
		err = serve(context.Background(), config{
			engine: adapter.Name, diracSets: "fdn", decksGiven: true, formatsRaw: "constructed", seats: 2,
			dir: t.TempDir(), handSmoother: bad,
			decks: setDeckDir(t, map[string]string{"a": "Stab", "b": "Stab"}),
		}, ln)
		_ = ln.Close()
		if err == nil || !strings.Contains(err.Error(), "-hand-smoother") {
			t.Fatalf("handSmoother=%d: got err %v, want -hand-smoother validation error", bad, err)
		}
	}
}

// The page's request decides (it always says 0 or 3); the server's flag only fills in for a request that is silent. What was
// played is in the record, which a replay deals from.
func TestHandSmootherReachesTheRecord(t *testing.T) {
	for _, tc := range []struct {
		name    string
		flag    int
		request map[string]any
		want    uint8
		refused bool
	}{
		{name: "the page's choice", request: map[string]any{"hand_smoother": 3}, want: 3},
		{name: "turned off, against the flag", flag: 3, request: map[string]any{"hand_smoother": 0}},
		{name: "silent request, flag", flag: 3, want: 3},
		{name: "silent request, no flag"}, // a game saved before the setting is made again so
		{name: "one shuffle is no choice", request: map[string]any{"hand_smoother": 1}, refused: true},
		{name: "too many", request: map[string]any{"hand_smoother": 6}, refused: true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			dir := t.TempDir()
			url, cancel, done := startServe(t, config{
				engine: adapter.Name, diracSets: "fdn", decksGiven: true, formatsRaw: "constructed", seats: 2, dir: dir,
				autoMana: true, botAutoPayMana: true, vsbot: true, vsbotSpectator: "public", handSmoother: tc.flag,
				decks: setDeckDir(t, map[string]string{"a": "Stab", "b": "Stab"}),
			})
			defer cancel()
			var tables []protocol.TableInfo
			for deadline := time.Now().Add(testutil.WaitBudget); ; time.Sleep(time.Second / 40) {
				if err := pollJSON(done, url+"/api/tables", &tables); err == nil {
					break
				} else if time.Now().After(deadline) {
					t.Fatal(err)
				}
			}
			body := map[string]any{"format": "constructed", "bot_policy": "bot", "humans": 1}
			maps.Copy(body, tc.request)
			code, raw := podPost(t, url, podBody(t, body))
			if tc.refused {
				if code != http.StatusBadRequest || !strings.Contains(string(raw), "hand_smoother") {
					t.Fatalf("%d %s, want a refusal", code, raw)
				}
				return
			}
			var made httpapi.CreateGameResponse
			if code != http.StatusOK || json.Unmarshal(raw, &made) != nil {
				t.Fatalf("%d %s", code, raw)
			}
			var rec struct {
				Table        string `json:"table"`
				HandSmoother uint8  `json:"hand_smoother"`
			}
			for deadline := time.Now().Add(testutil.WaitBudget); rec.Table == ""; time.Sleep(time.Second / 40) {
				if b, err := os.ReadFile(filepath.Join(dir, made.Table, "1.json")); err == nil {
					_ = json.Unmarshal(b, &rec)
				}
				if time.Now().After(deadline) {
					t.Fatal("no record of the match")
				}
			}
			if rec.HandSmoother != tc.want {
				t.Fatalf("recorded hand_smoother = %d, want %d", rec.HandSmoother, tc.want)
			}
		})
	}
}
