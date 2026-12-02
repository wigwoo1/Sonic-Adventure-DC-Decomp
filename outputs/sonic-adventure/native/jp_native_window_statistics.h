#ifndef JP_NATIVE_WINDOW_STATISTICS_H
#define JP_NATIVE_WINDOW_STATISTICS_H

#include "jp_native_window.h"

enum { JP_WINDOW_STATISTICS_DISJOINT = 104 };

struct jp_window_statistics {
    uint32_t submitted, presented, present_refresh, sync_refresh;
    int64_t sync_qpc;
};

/* Outputs are written only for a complete sample. A disjoint sample means
 * that deltas across that point cannot be compared. */
JP_PACKET_API int jp_window_query_statistics(struct jp_window *, struct jp_window_statistics *,
                                              struct jp_gpu_failure *);

#endif
