#include "host_frame_timing.h"

#include <assert.h>
#include <stdio.h>

int main(void)
{
    const uint32_t rates[] = {60, 120, 240};
    const uint32_t elapsed[] = {0, 1723, 99543, 12345678, 4166667, 87233923, 1000000000};
    for (unsigned rate = 0; rate < sizeof(rates) / sizeof(rates[0]); ++rate) {
        struct host_frame_timing timing;
        struct host_frame_batch batch;
        uint64_t total_ns = 0;
        uint64_t updates = 0;
        uint64_t frames = 0;
        assert(host_frame_timing_init(&timing, 60, rates[rate]));
        for (unsigned i = 0; i < 10000; ++i) {
            const uint32_t ns = elapsed[i % (sizeof(elapsed) / sizeof(elapsed[0]))];
            assert(host_frame_timing_advance(&timing, ns, &batch));
            total_ns += ns;
            updates += batch.simulation_steps;
            frames += batch.presentation_intervals;
            assert(updates == total_ns * 60 / 1000000000);
            assert(frames == total_ns * rates[rate] / 1000000000);
            assert(batch.interpolation_numerator == total_ns * 60 % 1000000000);
        }
    }

    struct host_frame_timing timing = {0};
    struct host_frame_batch batch = {0};
    assert(!host_frame_timing_advance(&timing, 1000, &batch));
    assert(!host_frame_timing_set_fps(&timing, 60));
    assert(!host_frame_timing_init(&timing, 60, 660));
    assert(!host_frame_timing_init(&timing, 0, 60));
    assert(!host_frame_timing_init(&timing, 1001, 60));
    assert(host_frame_timing_init(&timing, 30, 60));
    assert(host_frame_timing_advance(&timing, 16000000, &batch));
    assert(batch.simulation_steps == 0 && batch.presentation_intervals == 0);
    assert(host_frame_timing_set_fps(&timing, 60));
    assert(timing.presentation_phase == 960000000);
    assert(!host_frame_timing_set_fps(&timing, 0));
    assert(timing.presentation_hz == 60 && timing.presentation_phase == 960000000);
    assert(host_frame_timing_set_fps(&timing, 240));
    assert(timing.presentation_phase == 0 && timing.simulation_phase == 480000000);
    assert(host_frame_timing_advance(&timing, 17333334, &batch));
    assert(batch.simulation_steps == 1 && batch.presentation_intervals == 4);
    assert(batch.interpolation_numerator == 20);

    assert(host_frame_timing_init(&timing, 1000, 240));
    assert(host_frame_timing_advance(&timing, UINT32_MAX, &batch));
    assert(batch.simulation_steps == 4294 && batch.presentation_intervals == 1030);
    assert(batch.interpolation_numerator == 967295000);

    puts("Passed 30,000 timing samples and rate-switch, input, and limit checks.");
    return 0;
}
