#ifndef JP_NATIVE_HD_TEXTURES_H
#define JP_NATIVE_HD_TEXTURES_H

#include "jp_native_texture_quality.h"

/* Replacement for an encoded surface in the supplied retained frame.
 * RGBA is tightly packed, in top-down order, with straight alpha. The list
 * is sorted by unique surface_word and borrowed only for the rendering call. */
struct jp_hd_texture {
    uint32_t surface_word, width, height;
    const void *rgba;
    size_t bytes;
};

JP_PACKET_API int jp_window_render_hd_textures(struct jp_window *window, uint64_t frame,
    const struct jp_gpu_config *settings, uint32_t aspect_width, uint32_t aspect_height,
    uint32_t render_percent, uint32_t texture_percent, int hd_enabled,
    const struct jp_hd_texture *replacements, size_t replacement_count,
    struct jp_window_rect *content, struct jp_gpu_report *report, uint64_t *uploaded_texels,
    uint32_t *replacement_uploads, struct jp_gpu_failure *failure);

#endif
