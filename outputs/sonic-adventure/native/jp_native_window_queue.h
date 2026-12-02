#ifndef JP_NATIVE_WINDOW_QUEUE_H
#define JP_NATIVE_WINDOW_QUEUE_H

#include "jp_native_window.h"

/* The limit is shared by windows using the same D3D11 device. Zero resets the
 * system default. Get writes the active limit only on success. */
JP_PACKET_API int jp_window_set_queue_limit(struct jp_window *, unsigned, struct jp_gpu_failure *);
JP_PACKET_API int jp_window_get_queue_limit(struct jp_window *, unsigned *, struct jp_gpu_failure *);

#endif
