#include "jp_native_texture_quality.h"

int jp_window_render_texture_quality(struct jp_window *window, uint64_t frame,
    const struct jp_gpu_config *settings, uint32_t aspect_width, uint32_t aspect_height,
    uint32_t render_percent, uint32_t texture_percent, struct jp_window_rect *content,
    struct jp_gpu_report *report, uint64_t *uploaded_texels, struct jp_gpu_failure *failure)
{
    if (!valid_window(window) || !settings || !uploaded_texels ||
        (texture_percent != 0 && texture_percent != 25 && texture_percent != 50 &&
         texture_percent != 75 && texture_percent != 100)) {
        return fail(failure, JP_GPU_ARGUMENT, 0, E_INVALIDARG);
    }

    struct jp_gpu *gpu = window->gpu;
    const unsigned prior_percent = gpu->quality_percent;
    const uint64_t prior_count = gpu->quality_upload_texels;
    struct jp_gpu_config config = *settings;
    config.textures = texture_percent != 0;
    gpu->quality_percent = texture_percent;
    gpu->quality_upload_texels = 0;
    const int code = jp_window_render_scaled_frame(window, frame, &config, aspect_width,
        aspect_height, render_percent, content, report, failure);
    if (!code) {
        *uploaded_texels = gpu->quality_upload_texels;
    }
    gpu->quality_percent = prior_percent;
    gpu->quality_upload_texels = prior_count;
    return code;
}
