package httpapi

import (
	"fmt"
	"net/http"
	"slices"
	"strconv"

	"github.com/adams-shaun/gorge/server/host"
	"github.com/adams-shaun/gorge/server/protocol"
)

// lesson is GET /api/tables/{t}/matches/{k}/lesson: the turning point of a game
// the claim's seat has lost. The first call begins the search, and a client asks
// again until the state is no longer "looking" and more is not set, naming the steps it has (?have=N). "none" with more
// is a search that has paused: ?harder=1 lets it go on. ?turn=N is a search of its own, in turn N alone. ?chances=1 is
// the win chance of each turn instead. ?ready=1 only asks how long a search takes. DELETE stops the search, and so
// does nobody asking after it for a while. 409 is a game that can have no lesson, 404 a server without them.
func (h *handler) lesson(w http.ResponseWriter, r *http.Request) {
	t, k, ok := matchKey(w, r)
	if !ok {
		return
	}
	claim, granted := h.claimForTable(w, r, t)
	if !granted {
		return
	}
	g, err := h.reg.FinishedGame(t, k, claim.Seat)
	if err == nil && !slices.Contains(h.opts.Lessons.Policies(), g.Policy) {
		err = fmt.Errorf("%w: not on games against %s", host.ErrNoLesson, g.Policy)
	}
	if err != nil {
		writeSeatError(w, err)
		return
	}
	key := fmt.Sprintf("%s/%d", t, k)
	if q := r.URL.Query().Get("turn"); q != "" {
		if g.Turn, err = strconv.Atoi(q); err != nil || g.Turn < 1 {
			writeError(w, http.StatusBadRequest, "bad_request", "turn is a turn's number, from 1")
			return
		}
		key += "/" + strconv.Itoa(g.Turn)
	}
	if r.Method == http.MethodDelete {
		h.opts.Lessons.Leave(key)
		w.WriteHeader(http.StatusNoContent)
		return
	}
	if r.URL.Query().Get("ready") != "" {
		writeJSON(w, http.StatusOK, h.opts.Lessons.Ready(g))
		return
	}
	if r.URL.Query().Get("chances") != "" {
		writeJSON(w, http.StatusOK, h.opts.Lessons.Chances(key, g))
		return
	}
	if r.URL.Query().Get("harder") != "" {
		h.opts.Lessons.Harder(key)
	}
	l := h.opts.Lessons.Lesson(key, g)
	if have, _ := strconv.Atoi(r.URL.Query().Get("have")); have > 0 && l.Lesson != nil {
		rest := *l.Lesson
		rest.Own, rest.Best = []protocol.LessonStep{}, rest.Best[min(have, len(rest.Best)):]
		l.Lesson = &rest
	}
	writeJSON(w, http.StatusOK, l)
}
