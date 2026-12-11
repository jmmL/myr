module github.com/jmmL/myr

go 1.25.8

require github.com/adams-shaun/gorge v0.0.0

// Uses the thin myr-hooks fork of adams-shaun/gorge (~180 lines of hooks).
// For local builds with a sibling ../gorge checkout:
replace github.com/adams-shaun/gorge => ../gorge
