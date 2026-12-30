//go:build cgo && linux && amd64

package organic

import (
	"os"
	"strings"
)

// gonetCPUOK: the C forward is built with -march=x86-64-v3 on linux/amd64 (gonet_c.go), so it runs only where the CPU
// has every x86-64-v3 feature; /proc/cpuinfo's flags (lzcnt shows as abm).
func gonetCPUOK() bool {
	b, err := os.ReadFile("/proc/cpuinfo")
	if err != nil {
		return false
	}
	return cpuFlagsV3(string(b))
}

func cpuFlagsV3(cpuinfo string) bool {
	for _, ln := range strings.Split(cpuinfo, "\n") {
		k, v, ok := strings.Cut(ln, ":")
		if !ok || strings.TrimSpace(k) != "flags" {
			continue
		}
		have := map[string]bool{}
		for _, f := range strings.Fields(v) {
			have[f] = true
		}
		for _, f := range []string{"avx", "avx2", "bmi1", "bmi2", "f16c", "fma", "abm", "movbe", "xsave"} {
			if !have[f] {
				return false
			}
		}
		return true
	}
	return false
}
