package scensuite

import (
	"os"
	"path/filepath"
	"runtime"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/oracle"
)

const root = "../../.."

// updateEnv rewrites the baselines from this run instead of checking them.
const updateEnv = "DIRAC_UPDATE_SCENBRIDGE"

func corpusOrSkip(t *testing.T) string {
	t.Helper()
	dir, err := cardset.CorpusDir()
	if err != nil {
		t.Skipf("SKIP: scenario bridge NOT RUN: %v; link the corpus as .cards and run make dirac-tables", err)
	}
	return dir
}

// runSuite plays srcs and holds the run to the baseline file.
func runSuite(t *testing.T, srcs []Source, baseline string) {
	cardsDir := corpusOrSkip(t)
	cases, err := Load(srcs, nil)
	if err != nil {
		t.Fatal(err)
	}
	if len(cases) == 0 {
		t.Fatal("no scenario found")
	}
	c, err := oracle.OpenCorpus(cardsDir, "")
	if err != nil {
		t.Fatal(err)
	}
	res := Run(c, cases, NewTables(cardsDir), oracle.BridgeConfig{Seed: 1}, min(4, runtime.GOMAXPROCS(0)))
	t.Log(Summary(res))
	path := filepath.Join(root, "dirac/oracle/testdata/scenbridge", baseline)
	if os.Getenv(updateEnv) == "1" {
		if err := os.WriteFile(path, BaselineTSV(res), 0o644); err != nil {
			t.Fatal(err)
		}
		return
	}
	base, err := ReadBaseline(path)
	if err != nil {
		t.Fatalf("%v (%s=1 writes it)", err, updateEnv)
	}
	regs, rises := Compare(base, res)
	for _, r := range rises {
		t.Logf("rise: %s", r)
	}
	if len(rises) > 0 {
		t.Logf("%d rises: %s=1 records them", len(rises), updateEnv)
	}
	for _, r := range regs {
		t.Errorf("REGRESSION %s", r)
	}
}

// TestScenarioBridgeSuite plays dirac's own scenarios (testdata/scenbridge/scenarios)
// on dirac and gorge in lockstep and holds the outcomes to suite.baseline.tsv:
// a new divergence, or a scenario that stops agreeing, fails.
func TestScenarioBridgeSuite(t *testing.T) {
	runSuite(t, []Source{{Label: "suite", Root: filepath.Join(root, "dirac/oracle/testdata/scenbridge/scenarios")}}, "suite.baseline.tsv")
}

// TestScenarioBridgeCompliance plays the gorge-compliance corpora (about six
// thousand scenarios, about 15 s on 4 cores) when GORGE_COMPLIANCE names a
// checkout at the pin in testdata/scenbridge/COMPLIANCE_PIN, and holds them to
// compliance.baseline.tsv.
func TestScenarioBridgeCompliance(t *testing.T) {
	dir := os.Getenv("GORGE_COMPLIANCE")
	if dir == "" {
		t.Skip("SKIP: GORGE_COMPLIANCE names no gorge-compliance checkout")
	}
	runSuite(t, Compliance(dir), "compliance.baseline.tsv")
}
