#include "jp_native_hd_textures.h"

int jp_window_render_hd_textures(struct jp_window *window, uint64_t frame,
    const struct jp_gpu_config *settings, uint32_t aspect_width, uint32_t aspect_height,
    uint32_t render_percent, uint32_t texture_percent, int hd_enabled,
    const struct jp_hd_texture *replacements, size_t replacement_count,
    struct jp_window_rect *content, struct jp_gpu_report *report, uint64_t *uploaded_texels,
    uint32_t *replacement_uploads, struct jp_gpu_failure *failure)
{
    if (!valid_window(window) || !replacement_uploads || (hd_enabled != 0 && hd_enabled != 1)) {
        return fail(failure, JP_GPU_ARGUMENT, 0, E_INVALIDARG);
    }
    if (!hd_enabled || !texture_percent) {
        replacement_count = 0;
    }
    if (replacement_count && !replacements) {
        return fail(failure, JP_GPU_ARGUMENT, 0, E_INVALIDARG);
    }
    for (size_t i = 0; i < replacement_count; ++i) {
        const struct jp_hd_texture *hd = &replacements[i];
        if (hd->surface_word > 0x1fffff || (i && hd->surface_word <= replacements[i - 1].surface_word) ||
            !hd->width || hd->width > 8192 || !hd->height || hd->height > 8192 ||
            !hd->rgba || hd->bytes != (size_t)hd->width * hd->height * 4) {
            return fail(failure, JP_GPU_ARGUMENT, 0, E_INVALIDARG);
        }
    }

    struct jp_gpu *gpu = window->gpu;
    gpu->hd_textures = replacements;
    gpu->hd_count = replacement_count;
    gpu->hd_uploads = 0;
    const int code = jp_window_render_texture_quality(window, frame, settings, aspect_width, aspect_height,
        render_percent, texture_percent, content, report, uploaded_texels, failure);
    if (!code) {
        *replacement_uploads = gpu->hd_uploads;
    }
    gpu->hd_textures = NULL;
    gpu->hd_count = 0;
    gpu->hd_uploads = 0;
    return code;
}
