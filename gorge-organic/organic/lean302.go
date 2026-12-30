package organic

import (
	"os"

	"github.com/adams-shaun/gorge/dirac"
)

// Experiment 302: raw self-play's move without the repeated work, ORGANIC_LEANROW=1 (off by default).
//
// The old path (sample, then recordAct) encodes each decision three times: for the network, for the cache lookup that
// finds the same answer again, and for the record row. Every encoding also clears the whole projection (room for MaxObj
// objects). Nothing changes between the three, so one encoding serves all, and a raw seat needs no cache. The games, the
// rows and the slot's random draws are the same; only the counters differ (Evals, CacheHits, TokTrunc and OptTrunc count work
// no longer done).
var leanRow = os.Getenv("ORGANIC_LEANROW") == "1"

// pickLean is pick's raw recorded branch (Config.Record with BindRecordAct, no play-out or tree search).
func (z *modelSeat) pickLean(sl *slot) dirac.Action {
	ent := z.ev.askRow(sl)
	j, lp := z.sampleEnt(sl, ent)
	a := sl.d.Options[sl.optMap[j]]
	e := sl.e
	if e.cfg.Record && e.sb.Record != nil && z.ev.model == 0 && ent.n > 1 {
		z.recordRow(sl, ent, a, lp, false)
	}
	return a
}

// askRow is ask for the slot's own decision without the cache: row i holds the encoded decision when it returns.
func (p *pyEval) askRow(sl *slot) *evalEntry {
	e, i := p.e, p.i
	sl.canon = e.canonCombat(p.model) // exp 267, as ask does
	if int(p.model) >= len(e.gonets) || e.gonets[p.model] == nil {
		ent := p.ask(&sl.s, &sl.d) // the caller answers: its row may be reused while the slot is parked
		e.encodeAt(sl, &sl.s, &sl.d, i, &sl.sst)
		return ent
	}
	e.encodeAt(sl, &sl.s, &sl.d, i, &sl.sst)
	if e.leafHook != nil {
		e.leafHook(i, &sl.s, &sl.d)
	}
	e.sb.Model[i] = p.model
	sl.sst.Evals++
	sl.sst.GoEvals++
	e.goAnswer(i, p.model, &p.gs, WantBoth)
	if p.row == nil {
		p.row = new(evalEntry)
	}
	ent, O := p.row, e.cfg.Options
	n := int(e.b.NOpt[i])
	ent.n, ent.value = int32(n), e.sb.Value[i]
	copy(ent.logits[:n], e.sb.Logits[i*O:i*O+n])
	return ent
}
