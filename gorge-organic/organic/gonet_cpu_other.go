//go:build cgo && !(linux && amd64)

package organic

// gonetCPUOK: only linux/amd64 builds the C forward for a CPU level above the baseline (gonet_cpu_linux_amd64.go).
func gonetCPUOK() bool { return true }
