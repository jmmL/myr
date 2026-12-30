package organic

import (
	"encoding/json"
	"math"
	"os"
	"path/filepath"
	"slices"
	"testing"
)

const openTestNet = "../../organic/runs/074-a4/A/final.orgw"

type openEnd struct {
	winner, turns int32
	code          int32
}

// runOpen plays fixed deals in search mode with every model answered in Go (raw sampled) and returns each deal's end,
// the opening log by deal and the stats.
func runOpen(t *testing.T, deals []Deal, games int, edit func(*Config)) (map[int]openEnd, map[int]OpenRec, Stats) {
	t.Helper()
	if _, err := os.Stat(openTestNet); err != nil {
		t.Skip("a4 export not found")
	}
	cfg := Config{Decks: sampleDecks(t, 4), Batch: games, Opp: OppSelf, Deals: deals, Mulligans: 2, Search: true,
		GoNet: []string{openTestNet, openTestNet}, OpenLog: true, DealRng: true, MaxDecisions: 4000}
	if edit != nil {
		edit(&cfg)
	}
	e, b := newTestEnv(t, cfg)
	O, B := e.Config().Options, e.Config().Batch
	sb := &SearchBuffers{Model: make([]int32, B), Logits: make([]float32, B*O), Value: make([]float32, B)}
	if err := e.BindSearch(sb); err != nil {
		t.Fatal(err)
	}
	ends := map[int]openEnd{}
	logs := map[int]OpenRec{}
	collect := func() {
		for i := range b.EndGame {
			if b.EndGame[i] >= 0 {
				ends[int(b.EndDeal[i])] = openEnd{b.EndWinner[i], b.EndTurns[i], b.EndCode[i]}
			}
		}
		for _, r := range e.OpenLog() {
			if _, dup := logs[r.Deal]; dup {
				t.Fatalf("deal %d logged twice", r.Deal)
			}
			logs[r.Deal] = r
		}
	}
	if err := e.SearchReset(); err != nil {
		t.Fatal(err)
	}
	for step := 0; step < 1000000; step++ {
		collect()
		for i := range b.Active {
			if b.Active[i] == 1 {
				t.Fatal("a row reached the caller although every model is in Go")
			}
		}
		done := true
		for _, sl := range e.slots {
			done = done && sl.done
		}
		if done {
			break
		}
		if err := e.SearchStep(); err != nil {
			t.Fatal(err)
		}
	}
	collect()
	return ends, logs, e.Stats()
}

func pairedOpenDeals(n int) []Deal {
	var deals []Deal
	for k := 0; k < n; k++ {
		d := Deal{A: k % 4, B: (k + 1) % 4, Seed: uint64(9000 + k), Learner: k % 2}
		keep, redraw := d, d
		keep.Open, redraw.Open = OpenKeep, OpenRedraw
		deals = append(deals, keep, redraw)
	}
	return deals
}

// TestOpenForced (exp 090): the two legs of a paired opening start from the same first seven, play or draw and
// features; the keep leg keeps it, the redraw leg takes exactly one mulligan and puts one card back; every deal ends
// and is logged once; and the same deals reproduce exactly with another number of game slots (DealRng).
func TestOpenForced(t *testing.T) {
	deals := pairedOpenDeals(12)
	ends, logs, st := runOpen(t, deals, 6, nil)
	if len(ends) != len(deals) || len(logs) != len(deals) {
		t.Fatalf("%d deals, %d ends, %d logs", len(deals), len(ends), len(logs))
	}
	for k := 0; k < len(deals); k += 2 {
		kp, rd := logs[k], logs[k+1]
		if kp.Open != OpenKeep || rd.Open != OpenRedraw || kp.Seat != deals[k].Learner || rd.Seat != kp.Seat {
			t.Fatalf("deal %d: open %d/%d seat %d/%d", k, kp.Open, rd.Open, kp.Seat, rd.Seat)
		}
		if !slices.Equal(kp.Hand, rd.Hand) || kp.OnPlay != rd.OnPlay || !slices.Equal(kp.F, rd.F) || len(kp.Hand) != 7 {
			t.Fatalf("deal %d: legs start apart: %v %v", k, kp.Hand, rd.Hand)
		}
		if kp.Mulls != 0 || len(kp.Bottom) != 0 || rd.Mulls != 1 || len(rd.Bottom) != 1 || rd.Bottom[0] < 0 {
			t.Fatalf("deal %d: keep leg %d mulls %v, redraw leg %d mulls %v", k, kp.Mulls, kp.Bottom, rd.Mulls, rd.Bottom)
		}
		var lands float32
		for _, c := range kp.Hand {
			lands += cardF(t, c)
		}
		if lands != kp.F[0] {
			t.Fatalf("deal %d: features' first column %v, hand sum %v", k, kp.F[0], lands)
		}
	}
	ends2, logs2, _ := runOpen(t, deals, 4, nil)
	for k := range deals {
		if ends[k] != ends2[k] || !slices.Equal(logs[k].Bottom, logs2[k].Bottom) {
			t.Fatalf("deal %d does not reproduce: %+v %+v", k, ends[k], ends2[k])
		}
	}
	nat := 0
	for _, e := range ends {
		if e.code == EndNatural {
			nat++
		}
	}
	t.Logf("%d deals, %d natural ends, %d games, %d decisions", len(deals), nat, st.Games, st.Decisions)
}

var cardFCache []float32

// cardF is a pool card's first printed fact (the land type bit) for the feature check.
func cardF(t *testing.T, c int32) float32 {
	if cardFCache == nil {
		e, err := New(Config{Decks: sampleDecks(t, 1), Batch: 1})
		if err != nil {
			t.Fatal(err)
		}
		cardFCache = e.Cards.CardF
	}
	return cardFCache[int(c)*CardNF]
}

func writeOpenNet(t *testing.T, threshold float32) string {
	n := OpenNet{NF: OpenNF, Mean: make([]float32, OpenNF), Std: make([]float32, OpenNF), W: [][]float32{make([]float32, OpenNF)},
		B: [][]float32{{0}}, Out: []int{1}, Threshold: threshold}
	for j := range n.Std {
		n.Std[j] = 1
	}
	raw, _ := json.Marshal(n)
	p := filepath.Join(t.TempDir(), "open.json")
	if err := os.WriteFile(p, raw, 0o644); err != nil {
		t.Fatal(err)
	}
	return p
}

// TestOpenNetUnchanged (exp 090): an opening model that never redraws leaves every game exactly as without it (the
// seat's raw choice is still drawn), so an evaluation's unchanged deals cancel in a pair; one that always redraws
// redraws every first hand it judges and changes games.
func TestOpenNetUnchanged(t *testing.T) {
	var deals []Deal
	for k := 0; k < 16; k++ {
		deals = append(deals, Deal{A: k % 4, B: (k + 3) % 4, Seed: uint64(7000 + k/2), Learner: k % 2})
	}
	base, _, _ := runOpen(t, deals, 4, nil)
	never := writeOpenNet(t, 1e9)
	same, _, st := runOpen(t, deals, 4, func(c *Config) { c.OpenNet = []string{never} })
	for k := range deals {
		if base[k] != same[k] {
			t.Fatalf("deal %d changed under a never-redraw net: %+v %+v", k, base[k], same[k])
		}
	}
	if st.OpenDec != int64(len(deals)) || st.OpenMull != 0 {
		t.Fatalf("never net: %d judged, %d redrawn", st.OpenDec, st.OpenMull)
	}
	always := writeOpenNet(t, -1e9)
	diff, logs, st2 := runOpen(t, deals, 4, func(c *Config) { c.OpenNet = []string{always} })
	changed := 0
	for k := range deals {
		if base[k] != diff[k] {
			changed++
		}
		if !logs[k].NetMull || logs[k].Mulls < 1 {
			t.Fatalf("deal %d: always net did not redraw: %+v", k, logs[k])
		}
	}
	if st2.OpenDec != int64(len(deals)) || st2.OpenMull != st2.OpenDec || changed == 0 {
		t.Fatalf("always net: %d judged, %d redrawn, %d games changed", st2.OpenDec, st2.OpenMull, changed)
	}
	t.Logf("always-redraw net changed %d of %d games", changed, len(deals))
}

// TestOpenHidden (exp 090): the opening features see only the deciding seat's side. Swapping the opponent's deck
// (same seed, same learner deck) leaves the learner's features unchanged whenever its first seven is unchanged.
func TestOpenHidden(t *testing.T) {
	var deals []Deal
	for k := 0; k < 8; k++ {
		for _, b := range []int{1, 2, 3} {
			deals = append(deals, Deal{A: 0, B: b, Seed: uint64(5000 + k), Learner: 0, Open: OpenKeep})
		}
	}
	_, logs, _ := runOpen(t, deals, 6, nil)
	compared := 0
	for k := 0; k < len(deals); k += 3 {
		for j := 1; j < 3; j++ {
			a, b := logs[k], logs[k+j]
			if !slices.Equal(a.Hand, b.Hand) || a.OnPlay != b.OnPlay {
				continue
			}
			compared++
			if !slices.Equal(a.F, b.F) {
				t.Fatalf("deal %d vs %d: same hand and play, features differ with the opponent's deck", k, k+j)
			}
		}
	}
	if compared == 0 {
		t.Fatal("no deal kept its hand and play across opponent decks: nothing compared")
	}
	t.Logf("%d opponent-deck swaps compared", compared)
}

// TestOpenNetUnchangedPlayout (exp 090): the same with both seats on play-out search (sampled raw choices where
// search does not apply, PlayoutFrac 1): a never-redraw net leaves every game as it was, so the search confirmation
// can replay only the deals whose opening changed.
func TestOpenNetUnchangedPlayout(t *testing.T) {
	const pool = "../../draft-zero/data/gorge/pool.tsv"
	if _, err := os.Stat(pool); err != nil {
		t.Skip("pool not found")
	}
	var deals []Deal
	for k := 0; k < 8; k++ {
		deals = append(deals, Deal{A: k % 4, B: (k + 1) % 4, Seed: uint64(8100 + k/2), Learner: k % 2})
	}
	const G, R = 4, 6
	po := func(c *Config) {
		c.Batch, c.Playout, c.OppPlayout, c.PlayoutRows, c.PlayoutTurns, c.PlayoutDepth = G*(1+R), 2, 2, R, 2, 12
		c.PlayoutTau, c.PlayoutCap, c.OppBelief, c.OppBeliefPool, c.GoThreads = 0.02, 16, 400, pool, 2
	}
	base, _, st0 := runOpen(t, deals, G, po)
	never := writeOpenNet(t, 1e9)
	same, _, st := runOpen(t, deals, G, func(c *Config) { po(c); c.OpenNet = []string{never} })
	for k := range deals {
		if base[k] != same[k] {
			t.Fatalf("deal %d changed under a never-redraw net with play-out search: %+v %+v", k, base[k], same[k])
		}
	}
	if st.PoDecisions == 0 || st.PoDecisions != st0.PoDecisions || st.OpenDec != int64(len(deals)) {
		t.Fatalf("play-out decisions %d vs %d, judged %d", st.PoDecisions, st0.PoDecisions, st.OpenDec)
	}
	t.Logf("%d deals, %d play-out decisions, identical", len(deals), st.PoDecisions)
}

// TestOpenOnPlayAndLandColors verifies that OnPlay reflects the true coin-toss starter (s.StartingPlayer()) rather
// than always seat 0, and that OpenFeatures distinguishes land mana colors and castability.
func TestOpenOnPlayAndLandColors(t *testing.T) {
	var deals []Deal
	for k := 0; k < 24; k++ {
		deals = append(deals, Deal{A: k % 4, B: (k + 1) % 4, Seed: uint64(31000 + k), Learner: 0, Open: OpenKeep})
	}
	_, logs, _ := runOpen(t, deals, 6, nil)
	nPlay, nDraw := 0, 0
	for k := 0; k < len(deals); k++ {
		r := logs[k]
		if len(r.F) != OpenNF {
			t.Fatalf("deal %d: len(F)=%d want %d", k, len(r.F), OpenNF)
		}
		if r.OnPlay {
			nPlay++
			if r.F[2*CardNF] != 1 {
				t.Fatalf("deal %d: OnPlay true but feature %v", k, r.F[2*CardNF])
			}
		} else {
			nDraw++
			if r.F[2*CardNF] != 0 {
				t.Fatalf("deal %d: OnPlay false but feature %v", k, r.F[2*CardNF])
			}
		}
		// Land count one-hot sums to 1 and matches CardF land sum.
		lands := int(r.F[0] + 0.5)
		ohSum := float32(0)
		for j := 0; j < 8; j++ {
			ohSum += r.F[162+j]
		}
		if ohSum != 1 || r.F[162+min(lands, 7)] != 1 {
			t.Fatalf("deal %d: land one-hot mismatch for lands=%d: %v", k, lands, r.F[162:170])
		}
		// Non-land CMC histogram sums to 7 - lands.
		cmcSum := float32(0)
		for j := 0; j < 6; j++ {
			cmcSum += r.F[186+j]
		}
		if int(cmcSum+0.5) != 7-lands {
			t.Fatalf("deal %d: cmc hist sum %v != %d spells", k, cmcSum, 7-lands)
		}
		// Castable + unmet_with_fetch == 7 - lands.
		if int(r.F[208]+r.F[209]+0.5) != 7-lands {
			t.Fatalf("deal %d: unmet(%v)+castable(%v) != %d", k, r.F[208], r.F[209], 7-lands)
		}
	}
	if nPlay == 0 || nDraw == 0 {
		t.Fatalf("seat 0 OnPlay did not vary across seeds: play=%d draw=%d", nPlay, nDraw)
	}
	// Direct land color check: Plains vs Mountain produce different mana color features.
	e, err := New(Config{Decks: sampleDecks(t, 2), Batch: 1})
	if err != nil {
		t.Fatal(err)
	}
	plains, mountain := int32(-1), int32(-1)
	for c, nm := range e.Cards.Names {
		if nm == "Plains" {
			plains = int32(c)
		} else if nm == "Mountain" {
			mountain = int32(c)
		}
	}
	if plains < 0 || mountain < 0 {
		t.Fatal("Plains or Mountain missing from pool")
	}
	pProd, _, _, _ := e.Cards.cardManaStats(plains)
	mProd, _, _, _ := e.Cards.cardManaStats(mountain)
	if !pProd[0] || pProd[3] || !mProd[3] || mProd[0] {
		t.Fatalf("unexpected mana prod: plains=%v mountain=%v", pProd, mProd)
	}
	t.Logf("seat 0 on_play=%d on_draw=%d; land mana colors and curve invariants verified", nPlay, nDraw)
}

// TestOpenLegsManyMatchups (exp 090): with more matchups than the cache keeps (so unused rules tables are released
// and their registry slots reused) and many game goroutines, the two legs of every pair still start from the same
// opening and features. Run with -race.
func TestOpenLegsManyMatchups(t *testing.T) {
	files, _ := filepath.Glob("../../draft-zero/data/gorge/decks/FDN_top_0*.json")
	if len(files) < 200 {
		t.Skip("deck pool not found")
	}
	if _, err := os.Stat(openTestNet); err != nil {
		t.Skip("a4 export not found")
	}
	old := matchupCacheMax
	matchupCacheMax = 64
	defer func() { matchupCacheMax = old }()
	decks := files[:200]
	var deals []Deal
	for k := 0; k < 600; k++ {
		d := Deal{A: (k * 7) % 200, B: (k*13 + 5) % 200, Seed: uint64(31000 + k), Learner: k % 2}
		keep, redraw := d, d
		keep.Open, redraw.Open = OpenKeep, OpenRedraw
		deals = append(deals, keep, redraw)
	}
	const G = 128
	cfg := Config{Decks: decks, Batch: G, Opp: OppSelf, Deals: deals, Mulligans: 2, Search: true,
		GoNet: []string{openTestNet, openTestNet}, OpenLog: true, DealRng: true, MaxDecisions: 4000, Workers: 8}
	e, b := newTestEnv(t, cfg)
	O := e.Config().Options
	sb := &SearchBuffers{Model: make([]int32, G), Logits: make([]float32, G*O), Value: make([]float32, G)}
	if err := e.BindSearch(sb); err != nil {
		t.Fatal(err)
	}
	logs := map[int]OpenRec{}
	if err := e.SearchReset(); err != nil {
		t.Fatal(err)
	}
	for {
		for _, r := range e.OpenLog() {
			logs[r.Deal] = r
		}
		ended := false
		for i := range b.EndGame {
			ended = ended || b.EndGame[i] >= 0
		}
		done := true
		for _, sl := range e.slots {
			done = done && sl.done
		}
		if done && !ended {
			break
		}
		if err := e.SearchStep(); err != nil {
			t.Fatal(err)
		}
	}
	for _, r := range e.OpenLog() {
		logs[r.Deal] = r
	}
	bad := 0
	for k := 0; k < len(deals); k += 2 {
		x, y := logs[k], logs[k+1]
		if !slices.Equal(x.Hand, y.Hand) || !slices.Equal(x.F, y.F) {
			bad++
			t.Logf("pair %d: values %v %v", k/2, x.Value, y.Value)
		}
	}
	if bad > 0 || len(logs) != len(deals) {
		t.Fatalf("%d of %d pairs start apart (%d logs)", bad, len(deals)/2, len(logs))
	}
}

// TestBottomForced (exp 117): branching forced-bottom deals start from identical 7-card redrawn hands, put back
// the exact distinct card requested, and emit 306-float BottomFeatures for each unique candidate.
func TestBottomForced(t *testing.T) {
	files, _ := filepath.Glob("../../draft-zero/data/gorge/decks/FDN_top_0*.json")
	if len(files) < 8 {
		t.Skip("deck pool not found")
	}
	if _, err := os.Stat(openTestNet); err != nil {
		t.Skip("a4 export not found")
	}
	decks := files[:8]
	var deals []Deal
	for k := 0; k < 8; k++ {
		for bc := 1; bc <= 3; bc++ {
			deals = append(deals, Deal{A: k % 8, B: (k + 3) % 8, Seed: uint64(41000 + k), Learner: k % 2, Open: OpenRedraw, BottomChoice: bc})
		}
	}
	const G = 16
	cfg := Config{Decks: decks, Batch: G, Opp: OppSelf, Deals: deals, Mulligans: 2, Search: true,
		GoNet: []string{openTestNet, openTestNet}, OpenLog: true, DealRng: true, MaxDecisions: 4000, Workers: 2}
	e, b := newTestEnv(t, cfg)
	O := e.Config().Options
	sb := &SearchBuffers{Model: make([]int32, G), Logits: make([]float32, G*O), Value: make([]float32, G)}
	if err := e.BindSearch(sb); err != nil {
		t.Fatal(err)
	}
	logs := map[int]OpenRec{}
	if err := e.SearchReset(); err != nil {
		t.Fatal(err)
	}
	for {
		for _, r := range e.OpenLog() {
			logs[r.Deal] = r
		}
		ended := false
		for i := range b.EndGame {
			ended = ended || b.EndGame[i] >= 0
		}
		done := true
		for _, sl := range e.slots {
			done = done && sl.done
		}
		if done && !ended {
			break
		}
		if err := e.SearchStep(); err != nil {
			t.Fatal(err)
		}
	}
	for _, r := range e.OpenLog() {
		logs[r.Deal] = r
	}
	if len(logs) != len(deals) {
		t.Fatalf("got %d logs, want %d", len(logs), len(deals))
	}
	for k := 0; k < 8; k++ {
		base := logs[k*3]
		if len(base.BottomHand) != 7 || len(base.BottomCands) == 0 || len(base.BottomF) != len(base.BottomCands) {
			t.Fatalf("hand %d: bad bottom metadata: hand=%d cands=%d f=%d", k, len(base.BottomHand), len(base.BottomCands), len(base.BottomF))
		}
		for _, bf := range base.BottomF {
			if len(bf) != BottomNF {
				t.Fatalf("hand %d: BottomNF=%d want %d", k, len(bf), BottomNF)
			}
		}
		for bc := 0; bc < 3; bc++ {
			r := logs[k*3+bc]
			wantIdx := bc
			if wantIdx >= len(base.BottomCands) {
				wantIdx = len(base.BottomCands) - 1
			}
			if len(r.Bottom) != 1 || r.Bottom[0] != base.BottomCands[wantIdx] {
				t.Fatalf("hand %d branch %d: bottom=%v want %d", k, bc+1, r.Bottom, base.BottomCands[wantIdx])
			}
		}
	}
}

// TestBottomHidden (exp 117): BottomFeatures must not depend on the opponent's decklist.
func TestBottomHidden(t *testing.T) {
	files, _ := filepath.Glob("../../draft-zero/data/gorge/decks/FDN_top_0*.json")
	if len(files) < 4 {
		t.Skip("deck pool not found")
	}
	if _, err := os.Stat(openTestNet); err != nil {
		t.Skip("a4 export not found")
	}
	runOne := func(oppDeck string) map[int]OpenRec {
		decks := []string{files[0], oppDeck}
		deals := []Deal{{A: 0, B: 1, Seed: 42001, Learner: 0, Open: OpenRedraw, BottomChoice: 1}}
		cfg := Config{Decks: decks, Batch: 1, Opp: OppSelf, Deals: deals, Mulligans: 2, Search: true,
			GoNet: []string{openTestNet, openTestNet}, OpenLog: true, DealRng: true, MaxDecisions: 4000, Workers: 1}
		e, b := newTestEnv(t, cfg)
		O := e.Config().Options
		sb := &SearchBuffers{Model: make([]int32, 1), Logits: make([]float32, O), Value: make([]float32, 1)}
		if err := e.BindSearch(sb); err != nil {
			t.Fatal(err)
		}
		logs := map[int]OpenRec{}
		if err := e.SearchReset(); err != nil {
			t.Fatal(err)
		}
		for {
			for _, r := range e.OpenLog() {
				logs[r.Deal] = r
			}
			if b.EndGame[0] < 0 && e.slots[0].done {
				break
			}
			if err := e.SearchStep(); err != nil {
				t.Fatal(err)
			}
		}
		for _, r := range e.OpenLog() {
			logs[r.Deal] = r
		}
		return logs
	}
	a := runOne(files[1])[0]
	b := runOne(files[2])[0]
	if !slices.Equal(a.BottomHand, b.BottomHand) || !slices.Equal(a.BottomCands, b.BottomCands) {
		t.Fatalf("redrawn hand changed when opponent deck changed: %v vs %v", a.BottomHand, b.BottomHand)
	}
	for i := range a.BottomF {
		if !slices.Equal(a.BottomF[i], b.BottomF[i]) {
			t.Fatalf("BottomFeatures[%d] leaked opponent deck", i)
		}
	}
}

// TestBottomAndOpenUnchangedPlayout (exp 117): a never-redraw OpenNet + BottomNet leaves unchanged deals bit-for-bit
// identical to frozen a5.
func TestBottomAndOpenUnchangedPlayout(t *testing.T) {
	files, _ := filepath.Glob("../../draft-zero/data/gorge/decks/FDN_top_0*.json")
	if len(files) < 4 {
		t.Skip("deck pool not found")
	}
	if _, err := os.Stat(openTestNet); err != nil {
		t.Skip("a4 export not found")
	}
	dir := t.TempDir()
	openPath := filepath.Join(dir, "never_open.json")
	bottomPath := filepath.Join(dir, "dummy_bottom.json")
	writeConstNet := func(p string, nf int, thr float32) {
		ones := make([]float32, nf)
		for i := range ones {
			ones[i] = 1
		}
		doc := OpenNet{NF: nf, Mean: make([]float32, nf), Std: ones, W: [][]float32{make([]float32, nf)}, B: [][]float32{{0}}, Out: []int{1}, Threshold: thr}
		raw, _ := json.Marshal(doc)
		if err := os.WriteFile(p, raw, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	writeConstNet(openPath, OpenNF, 100.0)
	writeConstNet(bottomPath, BottomNF, 0.0)
	decks := files[:4]
	deals := []Deal{
		{A: 0, B: 1, Seed: 43001, Learner: 0},
		{A: 2, B: 3, Seed: 43002, Learner: 1},
	}
	runCfg := func(withNets bool) []int32 {
		cfg := Config{Decks: decks, Batch: 2, Opp: OppSelf, Deals: deals, Mulligans: 2, Search: true,
			GoNet: []string{openTestNet, openTestNet}, DealRng: true, MaxDecisions: 4000, Workers: 1}
		if withNets {
			cfg.OpenNet = []string{openPath, openPath}
			cfg.BottomNet = []string{bottomPath, bottomPath}
		}
		e, b := newTestEnv(t, cfg)
		O := e.Config().Options
		sb := &SearchBuffers{Model: make([]int32, 2), Logits: make([]float32, 2*O), Value: make([]float32, 2)}
		if err := e.BindSearch(sb); err != nil {
			t.Fatal(err)
		}
		if err := e.SearchReset(); err != nil {
			t.Fatal(err)
		}
		res := make([]int32, 2)
		for {
			for i := range b.EndGame {
				if b.EndGame[i] >= 0 {
					res[b.EndDeal[i]] = b.EndWinner[i]*10000 + b.EndTurns[i]
				}
			}
			if e.slots[0].done && e.slots[1].done && b.EndGame[0] < 0 && b.EndGame[1] < 0 {
				break
			}
			if err := e.SearchStep(); err != nil {
				t.Fatal(err)
			}
		}
		return res
	}
	r0 := runCfg(false)
	r1 := runCfg(true)
	if !slices.Equal(r0, r1) {
		t.Fatalf("unchanged deals differed: %v vs %v", r0, r1)
	}
}

// TestNestedAndOppMixShadow (exps 103 & 107): verifies nested follow-up search, favourite-only control,
// PoNestedTrig counter, and per-world OppMix all run cleanly without panics or mismatches.
func TestNestedAndOppMixShadow(t *testing.T) {
	files, _ := filepath.Glob("../../draft-zero/data/gorge/decks/FDN_top_0*.json")
	if len(files) < 4 {
		t.Skip("deck pool not found")
	}
	if _, err := os.Stat(openTestNet); err != nil {
		t.Skip("a4 export not found")
	}
	decks := files[:4]
	deals := []Deal{{A: 0, B: 1, Seed: 44001, Learner: 0}}
	cfg := Config{
		Decks: decks, Batch: 17, Opp: OppSelf, Deals: deals, Mulligans: 2, Search: true,
		GoNet: []string{openTestNet, openTestNet}, DealRng: true, MaxDecisions: 200, Workers: 1,
		Playout: 8, PlayoutRows: 16, PlayoutTurns: 2, PlayoutDepth: 20, PlayoutTau: 0.02, PlayoutCap: 8,
		OppBelief: 4, OppBeliefPool: "../../draft-zero/data/gorge/pool.tsv",
		Shadow: []ShadowCfg{
			{Salt: 1},
			{Nested: 1, Salt: 0},
			{Nested: 2, Salt: 0},
			{OppMix: []string{"", openTestNet}, Salt: 0},
		},
	}
	e, b := newTestEnv(t, cfg)
	O := e.Config().Options
	sb := &SearchBuffers{Model: make([]int32, 17), Logits: make([]float32, 17*O), Value: make([]float32, 17)}
	if err := e.BindSearch(sb); err != nil {
		t.Fatal(err)
	}
	if err := e.SearchReset(); err != nil {
		t.Fatal(err)
	}
	for {
		if e.slots[0].done && b.EndGame[0] < 0 {
			break
		}
		if err := e.SearchStep(); err != nil {
			t.Fatal(err)
		}
	}
	st := e.Stats()
	if st.ShDec[0][0]+st.ShDec[0][1]+st.ShDec[0][2]+st.ShDec[0][3] == 0 {
		t.Fatalf("expected searched decisions, got 0")
	}
	if st.ShFail[1] > 0 || st.ShFail[2] > 0 || st.ShFail[3] > 0 {
		t.Fatalf("shadow fails: %v", st.ShFail[:4])
	}
	t.Logf("nested_trig=%d/%d playouts, sh_dec=%v", st.PoNestedTrig, st.PoPlayouts, st.ShDec[0])
}

// TestOpenPossible (exp 144): the possible-hands block is appended when Config.OpenPossible is set, is the same for
// the same hand and play whatever the opponent's deck (no opponent information), spreads its other hands' values,
// and leaves every game exactly as without it (its random stream is its own).
func TestOpenPossible(t *testing.T) {
	var deals []Deal
	for k := 0; k < 8; k++ {
		for _, b := range []int{1, 2, 3} {
			deals = append(deals, Deal{A: 0, B: b, Seed: uint64(5000 + k), Learner: 0, Open: OpenKeep})
		}
	}
	base, _, _ := runOpen(t, deals, 6, nil)
	ends, logs, _ := runOpen(t, deals, 6, func(c *Config) { c.OpenPossible = 16 })
	for k := range deals {
		if base[k] != ends[k] {
			t.Fatalf("deal %d changed with the possible-hands block: %+v vs %+v", k, base[k], ends[k])
		}
	}
	spread := 0
	for k, r := range logs {
		if len(r.F) != OpenNF+PossNF {
			t.Fatalf("deal %d: %d features, want %d", k, len(r.F), OpenNF+PossNF)
		}
		b := r.F[OpenNF:]
		if b[0] < 0 || b[0] > 1 || b[2] < 0 || b[4] > b[5] {
			t.Fatalf("deal %d: block %v out of range", k, b)
		}
		if math.Abs(float64(b[3])-(float64(r.Value)-float64(b[1]))) > 1e-5 {
			t.Fatalf("deal %d: value minus mean %v, want %v", k, b[3], r.Value-b[1])
		}
		if b[2] > 0.01 {
			spread++
		}
	}
	if spread == 0 {
		t.Fatal("no opening's other hands differed in value: the block reads nothing")
	}
	compared := 0
	for k := 0; k < len(deals); k += 3 {
		for j := 1; j < 3; j++ {
			a, b := logs[k], logs[k+j]
			if !slices.Equal(a.Hand, b.Hand) || a.OnPlay != b.OnPlay {
				continue
			}
			compared++
			if !slices.Equal(a.F[OpenNF:], b.F[OpenNF:]) {
				t.Fatalf("deal %d vs %d: same hand and play, possible-hands block differs with the opponent's deck:\n%v\n%v",
					k, k+j, a.F[OpenNF:], b.F[OpenNF:])
			}
		}
	}
	if compared == 0 {
		t.Fatal("no deal kept its hand and play across opponent decks: nothing compared")
	}
	t.Logf("%d openings, %d with spread, %d opponent-deck swaps compared; e.g. %v", len(logs), spread, compared, logs[0].F[OpenNF:])
}
