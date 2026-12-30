package offerfuzz

import (
	_ "embed"
	"fmt"
	"regexp"
	"strings"
)

var (
	//go:embed cards-mh3.txt
	cardsMH3 string
	//go:embed cards-fdn.txt
	cardsFDN string
	//go:embed enablers.txt
	enablersList string
	//go:embed testdata/known.txt
	knownList string
)

// The fixed set of boards of the standing check, and how many of them must be
// played for it to have looked.
const (
	checkSeed    = 1
	checkGroups  = 40
	checkBoards  = 60
	checkAtLeast = 2350
)

// Check is the standing check: a fixed set of strange boards, on which every
// offered play must go through. testdata/known.txt names the faults already
// reported; new describes each other one, in a stable order, and unseen the
// known lines this run did not meet (fixed, or too rare for so few boards).
func Check(cardsDir string) (news, unseen []string, err error) {
	type rule struct {
		name string
		re   *regexp.Regexp
		met  bool
	}
	var known []*rule
	for _, l := range strings.Split(knownList, "\n") {
		if name, re, ok := strings.Cut(l, "\t"); ok && !strings.HasPrefix(l, "#") {
			x, err := regexp.Compile(re)
			if err != nil {
				return nil, nil, fmt.Errorf("known.txt, %s: %w", name, err)
			}
			known = append(known, &rule{name: name, re: x})
		}
	}
	all := Names(cardsFDN, Names(cardsMH3, nil))
	r := fuzz(all, Names(enablersList, nil), cardsDir, checkSeed, checkGroups, checkBoards)
	if r.n.Boards < checkAtLeast || len(r.missing) > 0 {
		return nil, nil, fmt.Errorf("too little was looked at: %d boards, cards not dealt %v, notes %v", r.n.Boards, r.missing, r.n.why)
	}
	for why := range r.n.why {
		if strings.Contains(why, "lowering panics") {
			return nil, nil, fmt.Errorf("%s", why)
		}
	}
next:
	for _, k := range sortedKeys(r.fails) {
		for _, x := range known {
			if x.re.MatchString(k) {
				x.met = true
				continue next
			}
		}
		news = append(news, fmt.Sprintf("new fault, %d times: %s\n%s", r.fails[k].Count, k, describe(*r.fails[k])))
	}
	for _, x := range known {
		if !x.met {
			unseen = append(unseen, x.name)
		}
	}
	return news, unseen, nil
}
