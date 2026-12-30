package organic

import "time"

// Where a search's time goes, for the app's speed test: exp 254's counters (ORGANIC_PPROF=counters) plus the applying
// of chosen moves. Counts only; no move depends on them.
var applyNs int64 // the web build runs one search thread

func applyStart() int64 {
	if !prof254On {
		return 0
	}
	return time.Now().UnixNano()
}

func applied(t int64) {
	if t != 0 {
		applyNs += time.Now().UnixNano() - t
	}
}

// Split is cumulative ns: network forwards, copying and dealing imagined games, rules (playing moves forward),
// listing options and encoding.
func Split() (net, copyDeal, rules, encode int64) {
	p254Reg.Lock()
	defer p254Reg.Unlock()
	for _, p := range p254Reg.shards {
		for s := range 2 {
			copyDeal += p.phNs[s][phCopy].Load() + p.phNs[s][phDeal].Load() + p.phNs[s][phRebuild].Load() + p.phNs[s][phMatch].Load()
			rules += p.phNs[s][phForced].Load()
			encode += p.phNs[s][phEncode].Load()
		}
		for s := range siteNum {
			for b := range bucketNames {
				net += p.hist[s].ns[b].Load()
			}
		}
	}
	return net, copyDeal, rules + applyNs, encode
}
