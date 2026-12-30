package offerfuzz

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

func TestOfferedPlays(t *testing.T) {
	dir, err := cardset.CorpusDir()
	if err != nil {
		t.Skip(err)
	}
	news, unseen, err := Check(dir)
	if err != nil {
		t.Fatal(err)
	}
	for _, n := range news {
		t.Error(n)
	}
	t.Logf("known faults not met in this run: %v", unseen)
}
