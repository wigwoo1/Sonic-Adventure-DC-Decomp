#ifndef JP_NATIVE_FRAME_PROFILER_H
#define JP_NATIVE_FRAME_PROFILER_H

#include "jp_native_window.h"

struct jp_frame_profiler;
struct jp_gpu_sample {
    uint64_t sequence, begin, end, frequency;
    uint32_t timing_valid;
};

enum { JP_PROFILE_PENDING = 100, JP_PROFILE_FULL = 101 };

/* Single owner thread. The profiler borrows a rendering context and owns
 * its query objects. Begin and end bracket a scene render before Present. */
JP_PACKET_API int jp_window_profiler_open(struct jp_window *, struct jp_frame_profiler **);
JP_PACKET_API int jp_window_profiler_close(struct jp_frame_profiler *);
JP_PACKET_API int jp_window_profiler_begin(struct jp_frame_profiler *);
JP_PACKET_API int jp_window_profiler_end(struct jp_frame_profiler *);
/* Pending and failures preserve the output. Polling does not flush or wait. */
JP_PACKET_API int jp_window_profiler_poll(struct jp_frame_profiler *, struct jp_gpu_sample *);
JP_PACKET_API int jp_window_profiler_flush(struct jp_frame_profiler *);

#endif
