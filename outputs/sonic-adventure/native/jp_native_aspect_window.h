#ifndef JP_NATIVE_ASPECT_WINDOW_H
#define JP_NATIVE_ASPECT_WINDOW_H

#include "jp_native_direct_window.h"

struct jp_window_rect {
    uint32_t x, y, width, height;
};

/* Fit a selected aspect inside the current backbuffer. Configured scene
 * coordinates remain the caller's responsibility. Pass two zeroes for fill.
 * The caller owns Present. Invalid input leaves the report and rect alone. */
JP_PACKET_API int jp_window_render_aspect_frame(struct jp_window *window, uint64_t frame,
    const struct jp_gpu_config *settings, uint32_t aspect_width, uint32_t aspect_height,
    struct jp_window_rect *content, struct jp_gpu_report *report, struct jp_gpu_failure *failure);

#endif
