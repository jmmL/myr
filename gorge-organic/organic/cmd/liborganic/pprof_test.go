package main

import (
	"bytes"
	"compress/gzip"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// burn keeps a goroutine on the CPU so the CPU profile has samples.
func burn(d time.Duration) int {
	n := 0
	for t0 := time.Now(); time.Since(t0) < d; {
		for i := 0; i < 1e5; i++ {
			n += i * i
		}
		_ = make([]byte, 4096) // something for the allocation profile
	}
	return n
}

// isProfile checks a file is a gzip-compressed profile.proto with content.
func isProfile(t *testing.T, path string) {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	zr, err := gzip.NewReader(bytes.NewReader(raw))
	if err != nil {
		t.Fatalf("%s: not gzip: %v", path, err)
	}
	body, err := io.ReadAll(zr)
	if err != nil || len(body) == 0 {
		t.Fatalf("%s: empty or broken profile (%d bytes, %v)", path, len(body), err)
	}
}

func TestPprofSegmentsAndStop(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("ORGANIC_PPROF_SEGMENT", "1")
	if err := pprofStart(dir, "cpu,alloc,mutex"); err != nil {
		t.Fatal(err)
	}
	if err := pprofStart(dir, "cpu"); err == nil {
		t.Fatal("a second start must be refused")
	}
	if org_pprof_active() != 1 {
		t.Fatal("not active after start")
	}
	burn(2500 * time.Millisecond)
	if err := pprofStop(); err != nil {
		t.Fatal(err)
	}
	if org_pprof_active() != 0 {
		t.Fatal("still active after stop")
	}
	cpu, _ := filepath.Glob(filepath.Join(dir, "cpu-*.pprof"))
	if len(cpu) < 2 {
		t.Fatalf("want >= 2 CPU segments after 2.5 s with 1 s segments, got %v", cpu)
	}
	for _, f := range cpu {
		isProfile(t, f)
	}
	for _, name := range []string{"allocs", "mutex"} {
		m, _ := filepath.Glob(filepath.Join(dir, name+"-*.pprof"))
		if len(m) != 1 {
			t.Fatalf("%s: want one file, got %v", name, m)
		}
		isProfile(t, m[0])
	}
	meta, _ := filepath.Glob(filepath.Join(dir, "pprof-*.json"))
	if len(meta) != 1 {
		t.Fatalf("meta: %v", meta)
	}
	if raw, _ := os.ReadFile(meta[0]); !strings.Contains(string(raw), `"stopped": true`) {
		t.Fatalf("meta not marked stopped: %s", raw)
	}
	if err := pprofStop(); err != nil { // a second stop is a no-op
		t.Fatal(err)
	}
	// and it can start again (a caller profiling two phases separately)
	dir2 := t.TempDir()
	t.Setenv("ORGANIC_PPROF_SEGMENT", "0")
	if err := pprofStart(dir2, "cpu"); err != nil {
		t.Fatal(err)
	}
	if err := pprofStop(); err != nil {
		t.Fatal(err)
	}
	if m, _ := filepath.Glob(filepath.Join(dir2, "cpu-*-000.pprof")); len(m) != 1 {
		t.Fatalf("restart: %v", m)
	}
}

func TestPprofWant(t *testing.T) {
	for spec, ok := range map[string]bool{"1": true, "all": true, "cpu": true, "mem,heap": true, "bogus": false, ",": false} {
		_, err := pprofWant(spec)
		if (err == nil) != ok {
			t.Errorf("%q: err %v", spec, err)
		}
	}
	w, _ := pprofWant("all")
	if !w["cpu"] || !w["allocs"] || !w["counters"] || len(w) != 3 {
		t.Errorf("all = %v", w)
	}
}

func TestPprofDefaultDir(t *testing.T) {
	t.Setenv("QUEUE_JOB_ID", "254-x")
	if d := pprofDefaultDir(); d != filepath.Join("organic", "runs", "pprof", "254-x") {
		t.Fatal(d)
	}
}
