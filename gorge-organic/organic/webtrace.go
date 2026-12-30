//go:build js && wasm && kern

package organic

import (
	"fmt"
	"hash/fnv"
	"os"
	"unsafe"
)

// A running hash of everything the C forward is given and everything it answers (WEB_TRACE=1), printed every so
// often: the first line where two devices differ says when they parted, and whether the questions or the answers did.
var (
	traceOn       = os.Getenv("WEB_TRACE") == "1"
	traceIn       = fnv.New64a()
	traceOut      = fnv.New64a()
	traceAsked    int
	traceAnswered int
)

func words[T float32 | int32](s []T) []byte {
	if len(s) == 0 {
		return nil
	}
	return unsafe.Slice((*byte)(unsafe.Pointer(&s[0])), 4*len(s))
}

func traceAsk(want int, tf []float32, ti []int32, ntok int, gf []float32, gi, oi []int32, of []float32, nopt int,
	deckI []int32, deckN []float32) {
	traceIn.Write(words([]int32{int32(want), int32(ntok), int32(nopt)}))
	for _, b := range [][]byte{words(tf[:ntok*TokNF]), words(ti[:ntok*TokNI]), words(gf[:GloNF]), words(gi[:GloNI]),
		words(oi[:nopt*OptNI]), words(of[:nopt*OptNF]), words(deckI), words(deckN)} {
		traceIn.Write(b)
	}
	traceAsked++
}

func traceAnswer(v []float32, logits []float32) {
	traceOut.Write(words(v))
	traceOut.Write(words(logits))
	if traceAnswered++; traceAnswered <= 10 || traceAnswered%250 == 0 {
		fmt.Printf("trace %d: asked %d %x, answered %x\n", traceAnswered, traceAsked, traceIn.Sum64(), traceOut.Sum64())
	}
}
