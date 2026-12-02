#ifndef JP_NATIVE_WINDOW_WAITABLE_H
#define JP_NATIVE_WINDOW_WAITABLE_H

#include "jp_native_window.h"

enum { JP_WINDOW_WAITABLE_NOT_READY = 105 };

JP_PACKET_API int jp_window_open_waitable(struct jp_gpu *, unsigned, unsigned, int,
                                          struct jp_window **, struct jp_gpu_failure *);
/* Consumes a readiness signal if one is available. This call never waits. */
JP_PACKET_API int jp_window_try_begin_frame(struct jp_window *, struct jp_gpu_failure *);

#endif
