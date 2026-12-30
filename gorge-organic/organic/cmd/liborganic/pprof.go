package main

// Exp 254: Go pprof for the engine library, off unless ORGANIC_PPROF is set. The library has no main(), so profiling
// starts when the library loads (init) and Python stops it at exit (organic/env.py registers org_pprof_stop with
// atexit). Settings (read once, at load):
//
//	ORGANIC_PPROF          comma list of profiles: cpu, allocs (alias alloc, mem), heap, mutex, block, goroutine,
//	                       counters (organic/prof254.go: world preparation by phase, bytes copied, network batch
//	                       histograms, worker barrier waits -> counters-<pid>.json); "1" / "all" = cpu,allocs,counters.
//	                       Unset, empty or "0": off (no cost).
//	ORGANIC_PPROF_DIR      output directory (created). Default organic/runs/pprof/<QUEUE_JOB_ID or "adhoc">
//	                       under the working directory, i.e. the run's own folder for queue jobs started at the root.
//	ORGANIC_PPROF_SEGMENT  seconds per CPU segment (default 0: one segment until stop). With N > 0 the CPU profile is
//	                       closed and a new one started every N seconds, and the other profiles are rewritten, so a
//	                       process the queue kills (no atexit) still leaves everything up to its last segment.
//	ORGANIC_PPROF_MEMRATE  runtime.MemProfileRate in bytes (default Go's 512 KiB; 1 = every allocation, slow).
//	ORGANIC_PPROF_RATE     mutex/block sampling rate (default 100: 1 in 100 events / 100 ns of blocking).
//
// Files: <dir>/cpu-<pid>-<seg>.pprof (one per segment; `go tool pprof` merges several files given together) and
// <dir>/<name>-<pid>.pprof for the others, plus <dir>/pprof-<pid>.json (settings, library build, start/stop times).
// Read with: go tool pprof -top <lib> <dir>/cpu-*.pprof   (or -http=: for the flame graph).
//
// Exports for callers that want explicit control: org_pprof_start(dir) (dir NULL/"" = the default above; profiles
// from ORGANIC_PPROF, or cpu,allocs if it is unset), org_pprof_stop(), org_pprof_active().
//
// Caution (darwin): CPU profiling delivers SIGPROF ~100 times a second to threads that may be inside Accelerate.
// Exp 090 found Go's async preemption (SIGURG) corrupting Accelerate products; SIGPROF only records a stack, but
// nobody has verified it is harmless there. Use profiles for where time goes, not for runs whose results count,
// until a lockstep with and without ORGANIC_PPROF has shown identical games.

/*
#include <stdint.h>
*/
import "C"

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"runtime/pprof"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/adams-shaun/gorge/organic"
)

type pprofState struct {
	mu      sync.Mutex
	active  bool
	dir     string
	want    map[string]bool
	segment time.Duration
	seg     int
	cpuFile *os.File
	stopCh  chan struct{}
	doneCh  chan struct{}
	started time.Time
}

var prof pprofState

func init() {
	v := strings.TrimSpace(os.Getenv("ORGANIC_PPROF"))
	if v == "" || v == "0" {
		return
	}
	if err := pprofStart(os.Getenv("ORGANIC_PPROF_DIR"), v); err != nil {
		fmt.Fprintf(os.Stderr, "liborganic: ORGANIC_PPROF: %v (profiling off)\n", err)
	}
}

func pprofWant(spec string) (map[string]bool, error) {
	want := map[string]bool{}
	for _, p := range strings.Split(strings.ToLower(spec), ",") {
		switch p = strings.TrimSpace(p); p {
		case "":
		case "1", "all", "true", "on":
			want["cpu"], want["allocs"], want["counters"] = true, true, true
		case "cpu", "allocs", "heap", "mutex", "block", "goroutine", "counters":
			want[p] = true
		case "alloc", "mem":
			want["allocs"] = true
		default:
			return nil, fmt.Errorf("unknown profile %q (cpu, allocs, heap, mutex, block, goroutine, counters, all)", p)
		}
	}
	if len(want) == 0 {
		return nil, fmt.Errorf("no profiles named in %q", spec)
	}
	return want, nil
}

func pprofDefaultDir() string {
	job := os.Getenv("QUEUE_JOB_ID")
	if job == "" {
		job = "adhoc"
	}
	return filepath.Join("organic", "runs", "pprof", job)
}

func envInt(name string, def int) int {
	if s := os.Getenv(name); s != "" {
		if n, err := strconv.Atoi(s); err == nil {
			return n
		}
		fmt.Fprintf(os.Stderr, "liborganic: %s=%q is not an integer; using %d\n", name, s, def)
	}
	return def
}

func pprofStart(dir, spec string) error {
	prof.mu.Lock()
	defer prof.mu.Unlock()
	if prof.active {
		return fmt.Errorf("already profiling into %s", prof.dir)
	}
	want, err := pprofWant(spec)
	if err != nil {
		return err
	}
	if dir == "" {
		dir = pprofDefaultDir()
	}
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	if r := envInt("ORGANIC_PPROF_MEMRATE", 0); r > 0 && (want["allocs"] || want["heap"]) {
		runtime.MemProfileRate = r // before the allocations it should see; set once, at load
	}
	rate := envInt("ORGANIC_PPROF_RATE", 100)
	if want["mutex"] {
		runtime.SetMutexProfileFraction(rate)
	}
	if want["block"] {
		runtime.SetBlockProfileRate(rate)
	}
	prof.dir, prof.want, prof.seg, prof.started = dir, want, 0, time.Now()
	organic.SetProf254(want["counters"]) // exp 254 counters (organic/prof254.go)
	prof.segment = time.Duration(envInt("ORGANIC_PPROF_SEGMENT", 0)) * time.Second
	if want["cpu"] {
		if err := prof.startCPU(); err != nil {
			return err
		}
	}
	prof.active = true
	prof.writeMeta(false)
	if prof.segment > 0 {
		prof.stopCh, prof.doneCh = make(chan struct{}), make(chan struct{})
		go prof.rotate(prof.stopCh, prof.doneCh, prof.segment)
	}
	fmt.Fprintf(os.Stderr, "liborganic: pprof %s -> %s (pid %d)\n", spec, dir, os.Getpid())
	return nil
}

// startCPU opens the next segment file and starts the CPU profiler. Caller holds mu.
func (p *pprofState) startCPU() error {
	f, err := os.Create(filepath.Join(p.dir, fmt.Sprintf("cpu-%d-%03d.pprof", os.Getpid(), p.seg)))
	if err != nil {
		return err
	}
	if err := pprof.StartCPUProfile(f); err != nil {
		f.Close()
		return err
	}
	p.cpuFile = f
	return nil
}

func (p *pprofState) stopCPU() {
	if p.cpuFile != nil {
		pprof.StopCPUProfile()
		p.cpuFile.Close()
		p.cpuFile = nil
	}
}

// writeOthers writes every non-CPU profile and the counters (cumulative: rewritten in place). Caller holds mu.
func (p *pprofState) writeOthers() {
	if p.want["counters"] {
		raw, _ := json.MarshalIndent(organic.Prof254Snapshot(), "", " ")
		path := filepath.Join(p.dir, fmt.Sprintf("counters-%d.json", os.Getpid()))
		if err := os.WriteFile(path+".tmp", raw, 0o644); err == nil {
			_ = os.Rename(path+".tmp", path)
		}
	}
	for _, name := range []string{"allocs", "heap", "mutex", "block", "goroutine"} {
		if !p.want[name] {
			continue
		}
		if name == "heap" {
			runtime.GC() // heap shows live objects as of the last GC
		}
		path := filepath.Join(p.dir, fmt.Sprintf("%s-%d.pprof", name, os.Getpid()))
		tmp := path + ".tmp"
		f, err := os.Create(tmp)
		if err != nil {
			fmt.Fprintf(os.Stderr, "liborganic: pprof %s: %v\n", name, err)
			continue
		}
		err = pprof.Lookup(name).WriteTo(f, 0)
		if cerr := f.Close(); err == nil {
			err = cerr
		}
		if err == nil {
			err = os.Rename(tmp, path)
		}
		if err != nil {
			fmt.Fprintf(os.Stderr, "liborganic: pprof %s: %v\n", name, err)
		}
	}
}

func (p *pprofState) writeMeta(stopped bool) {
	meta := map[string]any{
		"pid": os.Getpid(), "dir": p.dir, "profiles": p.want, "segment_s": p.segment.Seconds(), "segments": p.seg + 1,
		"started_utc": p.started.UTC().Format(time.RFC3339), "go": runtime.Version(), "gomaxprocs": runtime.GOMAXPROCS(0),
		"memprofilerate": runtime.MemProfileRate, "queue_job": os.Getenv("QUEUE_JOB_ID"), "stopped": stopped,
		"gonet": os.Getenv("ORGANIC_GONET"), "lib": os.Getenv("ORGANIC_LIB"),
	}
	if stopped {
		meta["stopped_utc"] = time.Now().UTC().Format(time.RFC3339)
		meta["wall_s"] = time.Since(p.started).Seconds()
	}
	raw, _ := json.MarshalIndent(meta, "", " ")
	_ = os.WriteFile(filepath.Join(p.dir, fmt.Sprintf("pprof-%d.json", os.Getpid())), raw, 0o644)
}

func (p *pprofState) rotate(stop, done chan struct{}, every time.Duration) {
	defer close(done)
	t := time.NewTicker(every)
	defer t.Stop()
	for {
		select {
		case <-stop:
			return
		case <-t.C:
			p.mu.Lock()
			if p.active {
				if p.want["cpu"] {
					p.stopCPU()
					p.seg++
					if err := p.startCPU(); err != nil {
						fmt.Fprintf(os.Stderr, "liborganic: pprof cpu segment: %v\n", err)
					}
				}
				p.writeOthers()
				p.writeMeta(false)
			}
			p.mu.Unlock()
		}
	}
}

func pprofStop() error {
	prof.mu.Lock()
	if !prof.active {
		prof.mu.Unlock()
		return nil
	}
	stopCh, doneCh := prof.stopCh, prof.doneCh
	prof.stopCh, prof.doneCh = nil, nil
	prof.mu.Unlock()
	if stopCh != nil {
		close(stopCh)
		<-doneCh
	}
	prof.mu.Lock()
	defer prof.mu.Unlock()
	prof.stopCPU()
	prof.writeOthers()
	prof.writeMeta(true)
	prof.active = false
	runtime.SetMutexProfileFraction(0)
	runtime.SetBlockProfileRate(0)
	organic.SetProf254(false)
	return nil
}

//export org_pprof_start
func org_pprof_start(dir *C.char) C.int {
	d := ""
	if dir != nil {
		d = C.GoString(dir)
	}
	spec := os.Getenv("ORGANIC_PPROF")
	if spec == "" || spec == "0" {
		spec = "cpu,allocs"
	}
	if err := pprofStart(d, spec); err != nil {
		return fail(err)
	}
	return 0
}

//export org_pprof_stop
func org_pprof_stop() C.int {
	if err := pprofStop(); err != nil {
		return fail(err)
	}
	return 0
}

//export org_pprof_active
func org_pprof_active() C.int {
	prof.mu.Lock()
	defer prof.mu.Unlock()
	if prof.active {
		return 1
	}
	return 0
}
