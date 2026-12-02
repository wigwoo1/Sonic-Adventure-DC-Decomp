#ifndef JP_NATIVE_TEXTURE_QUALITY_H
#define JP_NATIVE_TEXTURE_QUALITY_H

#include "jp_native_scaled_window.h"

/* Render one frame using original textures at 100%, reduced RGBA8 textures
 * at 75/50/25%, or the texture-free scene shader at 0%. The reported upload
 * count covers scene textures only. Render resolution is independent. */
JP_PACKET_API int jp_window_render_texture_quality(struct jp_window *window, uint64_t frame,
    const struct jp_gpu_config *settings, uint32_t aspect_width, uint32_t aspect_height,
    uint32_t render_percent, uint32_t texture_percent, struct jp_window_rect *content,
    struct jp_gpu_report *report, uint64_t *uploaded_texels, struct jp_gpu_failure *failure);

#endif
