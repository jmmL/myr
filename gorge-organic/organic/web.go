package organic

import "time"

// WebTimeLimit ends a searched move's play-outs after the round in which it has run this long (0: no limit, which is
// every measured bot). The web app's setting; its strength cost has not been measured.
var WebTimeLimit time.Duration
