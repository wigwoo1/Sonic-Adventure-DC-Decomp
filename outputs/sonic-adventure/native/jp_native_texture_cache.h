#ifndef JP_NATIVE_TEXTURE_CACHE_H
#define JP_NATIVE_TEXTURE_CACHE_H

#include "jp_native_hd_textures.h"

struct jp_texture_cache_stats {
    uint64_t hits, misses;
    size_t payload_bytes;
    uint32_t entries;
};

/* Configure an optional cache shared by windows on this renderer device.
 * Passing zero releases retained resources. Set the budget on the window
 * thread, as with other renderer mutations. */
JP_PACKET_API int jp_window_set_texture_cache(struct jp_window *, size_t budget);
JP_PACKET_API int jp_window_texture_cache_stats(struct jp_window *, struct jp_texture_cache_stats *);

#endif
