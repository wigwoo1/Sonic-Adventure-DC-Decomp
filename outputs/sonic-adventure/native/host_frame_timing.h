#ifndef HOST_FRAME_TIMING_H
#define HOST_FRAME_TIMING_H

#include <stdint.h>

struct host_frame_timing {
    uint32_t simulation_hz;
    uint32_t presentation_hz;
    uint32_t simulation_phase;
    uint32_t presentation_phase;
};

struct host_frame_batch {
    uint32_t simulation_steps;
    uint32_t presentation_intervals;
    uint32_t interpolation_numerator;
};

/* Phases and interpolation use a denominator of one billion. */
int host_frame_timing_init(struct host_frame_timing *timing, uint32_t simulation_hz,
                           uint32_t presentation_hz);
int host_frame_timing_set_fps(struct host_frame_timing *timing, uint32_t presentation_hz);

/* Call with monotonic elapsed time. Run every simulation step, then present
 * once if any presentation intervals elapsed. The host owns pause/resume and
 * decides how much elapsed time to pass after a suspension. */
int host_frame_timing_advance(struct host_frame_timing *timing, uint32_t elapsed_ns,
                              struct host_frame_batch *batch);

#endif
