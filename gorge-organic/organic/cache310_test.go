package organic

import (
	"fmt"
	"sync"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// TestCacheKey128 (exp 310): the hashed caches play exactly the games, searches and looks of the exact-input caches and
// of no cache, one ask at a time and batched, with one worker per search and with four sharing a table; every look is a
// hit or a forward, and hashing loses no hit (at a budget the exact-input caches never fill).
func TestCacheKey128(t *testing.T) {
	look202Skip(t)
	defer withImpl(t, GoNetCLoop)()
	deals := lookDeals(2, 30801)
	for _, c := range []struct {
		batch   bool
		threads int
	}{{false, 1}, {true, 1}, {true, 4}} {
		run := func(mb int, key128 bool) (map[int]lookEnd, Stats) {
			return runLook(t, deals, 2, 8, func(cfg *Config) {
				cfg.PlayoutLookTau = []float64{0.03, 0.03}
				cfg.PlayoutBatch, cfg.GoThreads = c.batch, c.threads
				cfg.LookCacheMB, cfg.PlayoutCacheMB, cfg.CacheKey128 = mb, mb, key128
			})
		}
		none, sn := run(0, false)
		exact, se := run(256, false)
		hashed, sh := run(4, true)
		if fmt.Sprint(none) != fmt.Sprint(exact) || fmt.Sprint(exact) != fmt.Sprint(hashed) {
			t.Fatalf("%+v: games differ:\n%v\n%v\n%v", c, none, exact, hashed)
		}
		for k, s := range []Stats{se, sh} {
			if sn.PoPlayouts != s.PoPlayouts || sn.PoStopWorlds != s.PoStopWorlds || sn.PoDecisions != s.PoDecisions ||
				sn.PoEvals != s.PoEvals || sn.LookDec != s.LookDec || sn.LookEvals != s.LookEvals || sn.LookMiss != s.LookMiss {
				t.Fatalf("%+v run %d: search differs", c, k)
			}
		}
		if sh.Lc251Calls != sh.LookEvals || sh.Lc251Hits+sh.Lc251Fwd != sh.Lc251Calls || sh.Lc251Full+sh.Pc142Full > 0 {
			t.Fatalf("%+v: look calls %d of %d, hits %d, forwards %d, full %d / %d", c, sh.Lc251Calls, sh.LookEvals,
				sh.Lc251Hits, sh.Lc251Fwd, sh.Lc251Full, sh.Pc142Full)
		}
		he, hh := se.Pc142Hits[0]+se.Pc142Hits[1], sh.Pc142Hits[0]+sh.Pc142Hits[1]
		if c.threads == 1 && (sh.Lc251Hits < se.Lc251Hits || hh < he) {
			t.Fatalf("%+v: hashing lost hits: looks %d -> %d, play-outs %d -> %d", c, se.Lc251Hits, sh.Lc251Hits, he, hh)
		}
		t.Logf("%+v: look hits %d -> %d of %d, play-out hits %d -> %d, largest look cache %d -> %d KiB", c, se.Lc251Hits,
			sh.Lc251Hits, sh.Lc251Calls, he, hh, se.Lc251Bytes>>10, sh.Lc251Bytes>>10)
	}
}

// TestCacheKey128Inputs (exp 310): at real play-out positions a value key ignores the options, a policy key does not,
// and changing any one word of the network's input, the network, the generation or the kind changes the key.
func TestCacheKey128Inputs(t *testing.T) {
	look202Skip(t)
	defer withImpl(t, GoNetCLoop)()
	var mu sync.Mutex
	checked := 0
	runLookEnv = func(e *Env) {
		e.leafHook = func(i int, _ *dirac.State, _ *dirac.Decision) {
			mu.Lock()
			defer mu.Unlock()
			if checked >= 20 {
				return
			}
			checked++
			T, O, b, net := e.cfg.Tokens, e.cfg.Options, e.b, e.gonets[0]
			nt, no := int(b.NTok[i]), int(b.NOpt[i])
			val, pol := e.key310(i, net, kindLook310), e.key310(i, net, WantLogits)
			if e.key310(i, nil, WantLogits) == pol || e.key310(i, net, WantValue) == val || e.key310(i, net, WantBoth) == pol {
				t.Error("the network or the kind is not in the key")
			}
			differs := func(what string, value bool) {
				if v := e.key310(i, net, kindLook310) != val; v != value {
					t.Errorf("%s: value key changed %v, want %v", what, v, value)
				}
				if e.key310(i, net, WantLogits) == pol {
					t.Errorf("%s: policy key unchanged", what)
				}
			}
			ints := func(what string, v []int32, value bool) {
				for k := range v {
					v[k] ^= 1
					differs(fmt.Sprint(what, k), value)
					v[k] ^= 1
				}
			}
			floats := func(what string, v []float32, value bool) {
				for k := range v {
					x := v[k]
					v[k] = x + 0.125
					differs(fmt.Sprint(what, k), value)
					v[k] = x
				}
			}
			ints("token int ", b.TokI[i*T*TokNI:(i*T+nt)*TokNI], true)
			floats("token float ", b.TokF[i*T*TokNF:(i*T+nt)*TokNF], true)
			ints("summary int ", b.GloI[i*GloNI:(i+1)*GloNI], true)
			floats("summary float ", b.GloF[i*GloNF:(i+1)*GloNF], true)
			ints("option int ", b.OptI[i*O*OptNI:(i*O+no)*OptNI], false)
			floats("option float ", b.OptF[i*O*OptNF:(i*O+no)*OptNF], false)
			for k := i * DeckK; k < (i+1)*DeckK && b.DeckI[k] != 0; k++ {
				ints("deck card ", b.DeckI[k:k+1:k+1], true)
				floats("deck count ", b.DeckN[k:k+1:k+1], true)
			}
			b.NTok[i]--
			differs("token count", true)
			b.NTok[i]++
			e.gen++
			differs("generation", true)
			e.gen--
			if e.key310(i, net, WantLogits) != pol {
				t.Error("the key does not repeat")
			}
			// the value itself, bit for bit, without the options
			var gs GoScratch
			lg := make([]float32, O)
			ref := e.forwardRow(i, net, &gs, lg, WantValue)
			oi, of, n := append([]int32(nil), b.OptI[i*O*OptNI:(i+1)*O*OptNI]...), append([]float32(nil), b.OptF[i*O*OptNF:(i+1)*O*OptNF]...), b.NOpt[i]
			clear(b.OptI[i*O*OptNI : (i+1)*O*OptNI])
			clear(b.OptF[i*O*OptNF : (i+1)*O*OptNF])
			b.NOpt[i] = 1
			if v := e.forwardRow(i, net, &gs, lg, WantValue); v != ref {
				t.Errorf("the value reads the options: %v, %v without", ref, v)
			}
			copy(b.OptI[i*O*OptNI:], oi)
			copy(b.OptF[i*O*OptNF:], of)
			b.NOpt[i] = n
		}
	}
	defer func() { runLookEnv = nil }()
	runLook(t, lookDeals(2, 30802), 2, 8, func(c *Config) { c.PlayoutLookTau = []float64{0.03, 0.03} })
	if checked < 20 {
		t.Fatalf("only %d positions checked", checked)
	}
}

// TestCache310Full: a full table refuses new answers, keeps the old ones, and takes answers again after a reset.
func TestCache310Full(t *testing.T) {
	c := new(cache310)
	n := (1 << 20) / entryBytes
	for i := 0; i < n+10; i++ {
		full, stored := c.put(key310{uint64(i), 7}, float32(i), nil, 1)
		if full != (i >= n) || stored == full {
			t.Fatalf("entry %d: full %v, stored %v", i, full, stored)
		}
	}
	if e, ok := c.get(key310{5, 7}); !ok || e.value != 5 {
		t.Fatal("an old answer is gone")
	}
	if _, ok := c.get(key310{uint64(n + 1), 7}); ok {
		t.Fatal("a refused answer was kept")
	}
	c.reset()
	if _, ok := c.get(key310{5, 7}); ok || c.bytes.Load() != 0 {
		t.Fatal("reset kept answers")
	}
	if _, stored := c.put(key310{1, 1}, 1, []float32{2, 3}, 1); !stored {
		t.Fatal("nothing stored after a reset")
	}
}

// TestExtCache297 (exp 297): 247's extended look with its policy answers kept (Config.CacheKey128) plays the same games
// with the same searches as without any cache, and the cache does answer some of them.
func TestExtCache297(t *testing.T) {
	look202Skip(t)
	defer withImpl(t, GoNetCLoop)()
	run := func(mb, threads int) (map[int]lookEnd, Stats) {
		return runLook(t, lookDeals(2, 29731), 2, 8, func(c *Config) {
			c.PlayoutLookTau, c.LookExt = []float64{0.03, 0.03}, []bool{true, true}
			c.LookCacheMB, c.CacheKey128, c.GoThreads = mb, mb > 0, threads
		})
	}
	none, s0 := run(0, 1)
	for _, threads := range []int{1, 4} {
		kept, s := run(4, threads)
		if fmt.Sprint(none) != fmt.Sprint(kept) || s.PoPlayouts != s0.PoPlayouts || s.PoEvals != s0.PoEvals ||
			s.LookEvals != s0.LookEvals || s.Ext247Greedy != s0.Ext247Greedy || s.Ext247Capped != s0.Ext247Capped {
			t.Fatalf("%d threads: different games or searches:\n%v\n%v", threads, none, kept)
		}
		asks := s.Ext247Greedy + s.Ext247Reply
		if s.Ext247Hits == 0 || s.Ext247Hits > asks || s0.Ext247Hits != 0 {
			t.Fatalf("%d threads: %d of %d policy asks answered (%d without a cache)", threads, s.Ext247Hits, asks, s0.Ext247Hits)
		}
		t.Logf("%d threads: %d of %d policy asks answered", threads, s.Ext247Hits, asks)
	}
}
