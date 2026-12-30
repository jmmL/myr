//go:build cgo

package organic

/*
#include <time.h>
static long long organic_thread_cpu_ns(void) {
	struct timespec t;
	if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t)) return 0;
	return (long long)t.tv_sec * 1000000000LL + t.tv_nsec;
}
*/
import "C"

// threadCPUNs is the calling thread's processor time (Linux and macOS); meaningful only under runtime.LockOSThread.
func threadCPUNs() int64 { return int64(C.organic_thread_cpu_ns()) }
