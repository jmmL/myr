/* The network for the web build: kern.c's products, and the engine's own C forward (gonet_c.h, gonet_rows.h; exported
 * here because they are static there). Built by build.sh with the engine's organic folder on the include path. */
#include "kern.c"
#include "gonet_c.h"
#include "gonet_rows.h"

#define EXPORT(name) __attribute__((export_name(name)))

EXPORT("wsize") int web_wsize(void) { return sizeof(gonet_w); }
EXPORT("insize") int web_insize(void) { return sizeof(gonet_rows_in); }
EXPORT("bufsize") int web_bufsize(const gonet_w* w, int T, int nopt) { return (int)gonet_buf_floats(w, T, nopt); }
EXPORT("rowsize") int web_rowsize(const gonet_w* w, int Tt, int H1, int NO, int maxT1, int n) {
	return (int)gonet_rows_floats(w, Tt, H1, NO, maxT1, n);
}
EXPORT("fwd") float web_fwd(const gonet_w* w, int want, const float* tf, const int32_t* ti, int T, const float* gf,
                            const int32_t* gi, const int32_t* oi, const float* of, int nopt, const int32_t* deckI,
                            const float* deckN, int deckK, float* logits, float* buf, int32_t* rows) {
	return gonet_forward(w, GONET_VEC, want, tf, ti, T, gf, gi, oi, of, nopt, deckI, deckN, deckK, logits, buf, rows);
}
EXPORT("fwdrows") void web_fwdrows(const gonet_w* w, const gonet_rows_in* in, float* buf, int32_t* ibuf) {
	gonet_forward_rows(w, GONET_VEC, in, buf, ibuf);
}
