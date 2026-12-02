#ifndef JP_NATIVE_WINDOW_TEARING_H
#define JP_NATIVE_WINDOW_TEARING_H

#include "jp_native_window.h"

/* Requests tearing support at creation. An unsupported request falls back
 * to the regular window. The query returns -1 for an invalid window. */
JP_PACKET_API int jp_window_open_tearing(struct jp_gpu *, unsigned, unsigned, int,
                                         struct jp_window **, struct jp_gpu_failure *);
JP_PACKET_API int jp_window_tearing_enabled(struct jp_window *);

#endif
