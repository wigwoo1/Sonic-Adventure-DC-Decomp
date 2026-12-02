#include "jp_native_texture_cache.h"

int jp_window_set_texture_cache(struct jp_window *window, size_t budget)
{
    if (!valid_window(window)) return JP_GPU_ARGUMENT;
    struct jp_gpu *gpu = window->gpu;
    struct texture_cache *replacement = budget ? calloc(1, sizeof(*replacement)) : NULL;
    if (budget && !replacement) return JP_GPU_ALLOCATION;
    if (replacement) replacement->budget = budget;
    close_texture_cache(gpu);
    gpu->texture_cache = replacement;
    return JP_GPU_OK;
}

int jp_window_texture_cache_stats(struct jp_window *window, struct jp_texture_cache_stats *stats)
{
    if (!valid_window(window) || !stats) return JP_GPU_ARGUMENT;
    const struct texture_cache *cache = window->gpu->texture_cache;
    *stats = cache ? cache->stats : (struct jp_texture_cache_stats){0};
    return JP_GPU_OK;
}
