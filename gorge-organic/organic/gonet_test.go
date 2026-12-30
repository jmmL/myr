package organic

// Parity of the Go forward pass with PyTorch (069). Needs an export from mtg-rl/organic/export_go.py:
//   ORGW=/path/a3.orgw go test ./organic -run GoNet -bench GoNet
// The export's NAME.parity.npz holds recorded positions and PyTorch's logits and value for them.

import (
	"archive/zip"
	"encoding/binary"
	"fmt"
	"io"
	"math"
	"os"
	"regexp"
	"strconv"
	"strings"
	"syscall"
	"testing"
)

type npyArr struct {
	shape []int
	f     []float32
	i     []int32
}

// readNPZ reads the float32 and int32 arrays of an .npz (numpy's uncompressed savez).
func readNPZ(t testing.TB, path string) map[string]npyArr {
	zr, err := zip.OpenReader(path)
	if err != nil {
		t.Fatal(err)
	}
	defer zr.Close()
	out := map[string]npyArr{}
	shapeRe := regexp.MustCompile(`'shape': \(([^)]*)\)`)
	descrRe := regexp.MustCompile(`'descr': '([^']*)'`)
	for _, f := range zr.File {
		rc, err := f.Open()
		if err != nil {
			t.Fatal(err)
		}
		b, _ := io.ReadAll(rc)
		rc.Close()
		hl := int(binary.LittleEndian.Uint16(b[8:10]))
		hdr := string(b[10 : 10+hl])
		data := b[10+hl:]
		var shape []int
		for _, s := range strings.Split(shapeRe.FindStringSubmatch(hdr)[1], ",") {
			if s = strings.TrimSpace(s); s != "" {
				v, _ := strconv.Atoi(s)
				shape = append(shape, v)
			}
		}
		a := npyArr{shape: shape}
		switch descrRe.FindStringSubmatch(hdr)[1] {
		case "<f4":
			a.f = make([]float32, len(data)/4)
			for i := range a.f {
				a.f[i] = math.Float32frombits(binary.LittleEndian.Uint32(data[4*i:]))
			}
		case "<i4":
			a.i = make([]int32, len(data)/4)
			for i := range a.i {
				a.i[i] = int32(binary.LittleEndian.Uint32(data[4*i:]))
			}
		default:
			continue
		}
		out[strings.TrimSuffix(f.Name, ".npy")] = a
	}
	return out
}

type parityCase struct {
	net *GoNet
	z   map[string]npyArr
	n   int
	T   int
	O   int
}

func loadParity(t testing.TB) parityCase {
	path := os.Getenv("ORGW")
	if path == "" {
		t.Skip("ORGW not set (an .orgw export from organic/export_go.py)")
	}
	net, err := LoadGoNet(path)
	if err != nil {
		t.Fatal(err)
	}
	z := readNPZ(t, strings.TrimSuffix(path, ".orgw")+".parity.npz")
	return parityCase{net, z, z["ntok"].shape[0], z["tok_i"].shape[1], z["opt_i"].shape[1]}
}

func (p parityCase) run(sc *GoScratch, r int, logits []float32) float32 {
	z, T, O := p.z, p.T, p.O
	var di []int32
	var dn []float32
	if d, ok := z["deck_i"]; ok { // exp 099 exports record each row's own list
		K := d.shape[1]
		di, dn = d.i[r*K:(r+1)*K], z["deck_n"].f[r*K:(r+1)*K]
	}
	return p.net.ForwardDeck(sc, z["tok_f"].f[r*T*TokNF:(r+1)*T*TokNF], z["tok_i"].i[r*T*TokNI:(r+1)*T*TokNI], int(z["ntok"].i[r]),
		z["glo_f"].f[r*GloNF:(r+1)*GloNF], z["glo_i"].i[r*GloNI:(r+1)*GloNI],
		z["opt_i"].i[r*O*OptNI:(r+1)*O*OptNI], z["opt_f"].f[r*O*OptNF:(r+1)*O*OptNF], int(z["nopt"].i[r]), di, dn, logits)
}

func TestGoNetParity(t *testing.T) {
	p := loadParity(t)
	sc := &GoScratch{}
	logits := make([]float32, p.O)
	var maxL, maxV float64
	for r := 0; r < p.n; r++ {
		v := p.run(sc, r, logits)
		if dv := math.Abs(float64(v - p.z["value"].f[r])); dv > maxV {
			maxV = dv
		}
		for j := 0; j < int(p.z["nopt"].i[r]); j++ {
			if dl := math.Abs(float64(logits[j] - p.z["logits"].f[r*p.O+j])); dl > maxL {
				maxL = dl
			}
		}
	}
	t.Logf("%d positions: max |logit diff| %.2e, max |value diff| %.2e", p.n, maxL, maxV)
	if maxL > 1e-3 || maxV > 1e-4 {
		t.Fatalf("Go forward differs from PyTorch: logits %.2e value %.2e", maxL, maxV)
	}
}

func BenchmarkGoNet(b *testing.B) {
	p := loadParity(b)
	sc := &GoScratch{}
	logits := make([]float32, p.O)
	var tok int
	for r := 0; r < p.n; r++ {
		tok += int(p.z["ntok"].i[r])
	}
	b.ReportMetric(float64(tok)/float64(p.n), "tokens/pos")
	cpu := cpuNanos
	b.ResetTimer()
	c0 := cpu()
	for i := 0; i < b.N; i++ {
		p.run(sc, i%p.n, logits)
	}
	b.ReportMetric(float64(cpu()-c0)/float64(b.N), "cpu-ns/pos")
	_ = fmt.Sprint()
}

// cpuNanos: process CPU time (exp 145: speed per CPU second, apart from the share of a busy machine).
func cpuNanos() int64 {
	var ru syscall.Rusage
	syscall.Getrusage(syscall.RUSAGE_SELF, &ru)
	return ru.Utime.Nano() + ru.Stime.Nano()
}

func TestErf32(t *testing.T) {
	var worst float64
	for x := -6.0; x <= 6; x += 0.001 {
		if d := math.Abs(float64(erf32(float32(x))) - math.Erf(x)); d > worst {
			worst = d
		}
	}
	if worst > 5e-7 { // ~4 float32 ulps at 1
		t.Fatalf("erf32 max abs error %.2e", worst)
	}
	t.Logf("erf32 max abs error %.2e", worst)
}
