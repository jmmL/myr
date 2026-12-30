//go:build cgo && linux && amd64

package organic

import "testing"

func TestCPUFlagsV3(t *testing.T) {
	v3 := "processor\t: 0\nflags\t\t: fpu sse2 avx avx2 bmi1 bmi2 f16c fma abm movbe xsave\n"
	if !cpuFlagsV3(v3) {
		t.Fatal("x86-64-v3 flags not recognised")
	}
	if cpuFlagsV3("flags\t\t: fpu sse2 avx bmi1 bmi2 f16c fma abm movbe xsave\n") {
		t.Fatal("a CPU without avx2 passed")
	}
	if cpuFlagsV3("processor\t: 0\n") {
		t.Fatal("no flags line passed")
	}
	if gonetCPUOK() != (gonetCLoad != nil) {
		t.Fatalf("gonetCPUOK %v but C forward loaded %v", gonetCPUOK(), gonetCLoad != nil)
	}
}
