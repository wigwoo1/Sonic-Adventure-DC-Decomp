#include "host_frame_timing.h"

#define NS_PER_SECOND UINT32_C(1000000000)
#define MAX_SIMULATION_HZ UINT32_C(1000)

static int valid_fps(uint32_t fps)
{
    return fps == 60 || fps == 120 || fps == 240;
}

int host_frame_timing_init(struct host_frame_timing *timing, uint32_t simulation_hz,
                           uint32_t presentation_hz)
{
    if (!timing || !simulation_hz || simulation_hz > MAX_SIMULATION_HZ ||
        !valid_fps(presentation_hz)) {
        return 0;
    }

    *timing = (struct host_frame_timing){simulation_hz, presentation_hz, 0, 0};
    return 1;
}

int host_frame_timing_set_fps(struct host_frame_timing *timing, uint32_t presentation_hz)
{
    if (!timing || !timing->simulation_hz || !valid_fps(presentation_hz)) {
        return 0;
    }

    if (timing->presentation_hz != presentation_hz) {
        timing->presentation_hz = presentation_hz;
        timing->presentation_phase = 0;
    }
    return 1;
}

int host_frame_timing_advance(struct host_frame_timing *timing, uint32_t elapsed_ns,
                              struct host_frame_batch *batch)
{
    if (!timing || !timing->simulation_hz || !batch) {
        return 0;
    }

    const uint64_t simulation = timing->simulation_phase +
        (uint64_t)elapsed_ns * timing->simulation_hz;
    const uint64_t presentation = timing->presentation_phase +
        (uint64_t)elapsed_ns * timing->presentation_hz;

    timing->simulation_phase = (uint32_t)(simulation % NS_PER_SECOND);
    timing->presentation_phase = (uint32_t)(presentation % NS_PER_SECOND);
    *batch = (struct host_frame_batch){
        (uint32_t)(simulation / NS_PER_SECOND),
        (uint32_t)(presentation / NS_PER_SECOND),
        timing->simulation_phase,
    };
    return 1;
}
