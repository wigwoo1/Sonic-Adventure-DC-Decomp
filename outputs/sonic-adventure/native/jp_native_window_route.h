#ifndef JP_NATIVE_WINDOW_ROUTE_H
#define JP_NATIVE_WINDOW_ROUTE_H

#include "jp_native_window.h"

struct jp_window_route {
    uint32_t render_luid_low;
    int32_t render_luid_high;
    uint32_t output_luid_low;
    int32_t output_luid_high;
    uint32_t output_matches;
    uint32_t backbuffer_width, backbuffer_height;
    int32_t monitor_left, monitor_top, monitor_right, monitor_bottom;
    wchar_t render_adapter[128], output_adapter[128], monitor_name[32];
};

/* Output adapter fields are available only when exactly one attached DXGI
 * output matches the window's desktop monitor. LUIDs are local to this boot. */
JP_PACKET_API int jp_window_query_route(struct jp_window *, struct jp_window_route *,
                                        struct jp_gpu_failure *);

#endif
