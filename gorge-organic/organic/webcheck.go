//go:build js && wasm && kern

package organic

// The web app's network check. One device gave two different answers for one position (the C forward and the Go
// forward), so the app asks each way of computing for known positions and compares.

// The ways of computing: the C forward one row at a time and batched (kern.wasm), and the Go forward.
const (
	CheckC     = "one at a time"
	CheckBatch = "batched"
	CheckGo    = "plain Go"
)

// RecordRow, when set, is shown every position the C forward is asked about (to make check.json).
var RecordRow func(Row)

// NetAnswers is r's value and then its option scores, computed the given way.
func NetAnswers(n *GoNet, way string, r Row) []float32 {
	logits := make([]float32, max(r.NOpt, 1))
	var v float32
	switch way {
	case CheckC:
		var sc GoScratch
		v = webForward(n, &sc, 0, WantBoth, r.TokF, r.TokI, r.NTok, r.GloF, r.GloI, r.OptI, r.OptF, r.NOpt, r.DeckI, r.DeckN, logits)
	case CheckBatch:
		var bs GoBatchScratch
		value := []float32{0}
		src := &rowsSrc{T: r.NTok, O: max(r.NOpt, 1), deckK: len(r.DeckI), tf: r.TokF, gf: r.GloF, of: r.OptF, deckN: r.DeckN,
			ti: r.TokI, gi: r.GloI, oi: r.OptI, ntok: []int32{int32(r.NTok)}, nopt: []int32{int32(r.NOpt)}, deckI: r.DeckI,
			logits: logits, value: value}
		webForwardRows(n, &bs, 0, src, []int32{0}, []int32{WantBoth})
		v = value[0]
	default:
		var sc GoScratch
		v = n.forwardGo(&sc, WantBoth, r.TokF, r.TokI, r.NTok, r.GloF, r.GloI, r.OptI, r.OptF, r.NOpt, r.DeckI, r.DeckN, logits)
	}
	return append([]float32{v}, logits[:r.NOpt]...)
}

// UseGoForward stops using kern.wasm's forward.
func UseGoForward() { gonetImpl = GoNetGo }
