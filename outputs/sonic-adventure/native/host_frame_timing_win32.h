#ifndef HOST_FRAME_TIMING_WIN32_H
#define HOST_FRAME_TIMING_WIN32_H

#include <windows.h>
#include "host_frame_timing.h"

struct host_frame_timing_win32 {
    struct host_frame_timing timing;
    HANDLE timer;
    uint64_t frequency;
    uint64_t last_counter;
    uint64_t remainder;
};

enum host_frame_wait_result {
    HOST_FRAME_WAIT_ERROR = -1,
    HOST_FRAME_WAIT_MESSAGE,
    HOST_FRAME_WAIT_BATCH,
    HOST_FRAME_WAIT_REBASE,
};

/* Zero-initialize before opening. Use and close on the window's thread. */
int host_frame_timing_win32_open(struct host_frame_timing_win32 *clock,
                                 uint32_t simulation_hz, uint32_t presentation_hz);
void host_frame_timing_win32_close(struct host_frame_timing_win32 *clock);
/* Discard elapsed wall time explicitly after pause or suspension. */
int host_frame_timing_win32_rebase(struct host_frame_timing_win32 *clock);
/* Dispatch pending window messages on MESSAGE. On BATCH, run every step due
 * and present at most once. No message is removed by this function. */
enum host_frame_wait_result host_frame_timing_win32_next(
    struct host_frame_timing_win32 *clock, struct host_frame_batch *batch);

#endif
