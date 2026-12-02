#include "jp_native_target_pool.h"

int jp_window_set_target_pool(struct jp_window *window, size_t budget)
{
    if (!valid_window(window)) return JP_GPU_ARGUMENT;
    struct target_pool *replacement = budget ? calloc(1, sizeof(*replacement)) : NULL;
    if (budget && !replacement) return JP_GPU_ALLOCATION;
    if (replacement) replacement->budget = budget;
    close_target_pool(window->gpu);
    window->gpu->target_pool = replacement;
    return JP_GPU_OK;
}

int jp_window_target_pool_stats(struct jp_window *window, struct jp_target_pool_stats *stats)
{
    if (!valid_window(window) || !stats) return JP_GPU_ARGUMENT;
    const struct target_pool *pool = window->gpu->target_pool;
    *stats = pool ? pool->counts : (struct jp_target_pool_stats){0};
    return JP_GPU_OK;
}
