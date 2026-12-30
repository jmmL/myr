package httpapi

import (
	"errors"
	"mime"
	"net/http"
	"strconv"
	"time"

	"github.com/adams-shaun/gorge/server/history"
)

// playedByHeader is how the page says who plays the game it asks for. The body stays what every other caller sends.
const playedByHeader = "Played-By"

func playedBy(r *http.Request) string {
	if by := r.Header.Get(playedByHeader); by == "person" || by == "test" {
		return by
	}
	return ""
}

// mountHistory serves the person's finished games: /api/history/games and /lessons are the rows, /lines?game=ID&turn=N a
// lesson with its boards, and POST /import adds the games of a file that the web version exported.
func (h *handler) mountHistory(mux *http.ServeMux) {
	s := h.opts.History
	if s == nil {
		return
	}
	rows := func(list func() ([]history.Row, error)) http.HandlerFunc {
		return func(w http.ResponseWriter, _ *http.Request) {
			rs, err := list()
			if err != nil {
				writeError(w, http.StatusInternalServerError, "internal", err.Error())
				return
			}
			if rs == nil {
				rs = []history.Row{}
			}
			writeJSON(w, http.StatusOK, rs)
		}
	}
	mux.HandleFunc("GET /api/history/games", rows(s.Games))
	mux.HandleFunc("GET /api/history/lessons", rows(s.Lessons))
	mux.HandleFunc("GET /api/history/lines", func(w http.ResponseWriter, r *http.Request) {
		turn, err := strconv.Atoi(r.URL.Query().Get("turn"))
		if err != nil {
			writeError(w, http.StatusBadRequest, "bad_request", "turn is a turn's number, 0 for the whole game")
			return
		}
		l, err := s.Lines(r.URL.Query().Get("game"), turn)
		switch {
		case err != nil:
			writeError(w, http.StatusInternalServerError, "internal", err.Error())
		case l == nil:
			writeError(w, http.StatusNotFound, "not_found", "no such turning point")
		default:
			writeJSON(w, http.StatusOK, l)
		}
	})
	mux.HandleFunc("POST /api/history/import", func(w http.ResponseWriter, r *http.Request) {
		// Another site's page can't send this type without asking this server first, which refuses.
		if t, _, err := mime.ParseMediaType(r.Header.Get("Content-Type")); err != nil || t != "application/json" {
			writeError(w, http.StatusUnsupportedMediaType, "bad_request", "an exported history is application/json")
			return
		}
		_ = http.NewResponseController(w).SetReadDeadline(time.Now().Add(importTime))
		n, err := s.Import(http.MaxBytesReader(w, r.Body, maxImport))
		if errors.Is(err, history.ErrFile) {
			writeError(w, http.StatusBadRequest, "bad_request", err.Error())
			return
		}
		if err != nil {
			writeError(w, http.StatusInternalServerError, "internal", err.Error())
			return
		}
		writeJSON(w, http.StatusOK, n)
	})
	for _, p := range []string{"/api/history/games", "/api/history/lessons", "/api/history/lines", "/api/history/import"} {
		mux.HandleFunc(p, methodNotAllowed)
	}
}

// maxImport bounds an exported history: thousands of games.
const maxImport = 4 << 30

// importTime is how long one may take to arrive.
const importTime = 10 * time.Minute
