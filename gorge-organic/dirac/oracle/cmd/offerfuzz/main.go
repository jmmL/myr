// Command offerfuzz looks for plays the kernel offers and cannot carry out
// (dirac/oracle/offerfuzz, and the README there).
package main

import (
	"os"

	"github.com/adams-shaun/gorge/dirac/oracle/offerfuzz"
)

func main() { os.Exit(offerfuzz.Main()) }
