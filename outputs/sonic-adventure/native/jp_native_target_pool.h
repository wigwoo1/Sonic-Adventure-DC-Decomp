#ifndef JP_NATIVE_TARGET_POOL_H
#define JP_NATIVE_TARGET_POOL_H

#include "jp_native_window.h"

struct jp_target_pool_stats {
    uint64_t color_creations, depth_creations, color_hits, depth_hits;
    size_t retained_bytes;
    uint32_t retained_targets;
};

/* On the window thread, enable scratch color/depth reuse for its GPU device.
 * A zero budget disables reuse and releases the retained resources. */
JP_PACKET_API int jp_window_set_target_pool(struct jp_window *, size_t budget);
JP_PACKET_API int jp_window_target_pool_stats(struct jp_window *, struct jp_target_pool_stats *);

#endif
