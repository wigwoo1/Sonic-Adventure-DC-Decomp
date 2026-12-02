#ifndef JP_NATIVE_WINDOW_BUFFERS_H
#define JP_NATIVE_WINDOW_BUFFERS_H

#include "jp_native_window.h"

/* Opens a regular window with an explicit two- or three-buffer swapchain. */
JP_PACKET_API int jp_window_open_with_buffers(struct jp_gpu *, unsigned, unsigned, int, unsigned,
                                              struct jp_window **, struct jp_gpu_failure *);
JP_PACKET_API int jp_window_get_buffer_count(struct jp_window *, unsigned *, struct jp_gpu_failure *);

#endif
