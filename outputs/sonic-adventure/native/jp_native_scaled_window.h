#ifndef JP_NATIVE_SCALED_WINDOW_H
#define JP_NATIVE_SCALED_WINDOW_H

#include "jp_native_aspect_window.h"

/* Scale the internal render size to 1–100% of the fitted content rectangle.
 * The report gives the internal size and content gives the backbuffer rectangle.
 * Compositing uses nearest-pixel loads with no sampler or CPU image transfer. */
JP_PACKET_API int jp_window_render_scaled_frame(struct jp_window *window, uint64_t frame,
    const struct jp_gpu_config *settings, uint32_t aspect_width, uint32_t aspect_height,
    uint32_t scale_percent, struct jp_window_rect *content, struct jp_gpu_report *report,
    struct jp_gpu_failure *failure);

#endif
