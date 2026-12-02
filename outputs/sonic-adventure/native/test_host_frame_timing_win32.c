#include "host_frame_timing_win32.h"

#include <assert.h>
#include <stdio.h>

static DWORD WINAPI post_quit(void *context)
{
    const DWORD window_thread = *(const DWORD *)context;
    Sleep(20);
    return PostThreadMessageW(window_thread, WM_QUIT, 37, 0) ? 0 : 1;
}

int main(void)
{
    const uint32_t rates[] = {60, 120, 240};
    for (unsigned i = 0; i < sizeof(rates) / sizeof(rates[0]); ++i) {
        struct host_frame_timing_win32 clock = {0};
        struct host_frame_batch batch;
        uint64_t updates = 0;
        uint64_t scheduled = 0;
        uint64_t presentation_batches = 0;
        assert(host_frame_timing_win32_open(&clock, 60, rates[i]));
        assert(!host_frame_timing_win32_open(&clock, 60, rates[i]));
        const uint64_t start = clock.last_counter;

        do {
            assert(host_frame_timing_win32_next(&clock, &batch) == HOST_FRAME_WAIT_BATCH);
            updates += batch.simulation_steps;
            scheduled += batch.presentation_intervals;
            presentation_batches += batch.presentation_intervals != 0;
        } while (clock.last_counter - start < clock.frequency / 2);

        const uint64_t elapsed = (clock.last_counter - start) * UINT64_C(1000000000) /
            clock.frequency;
        assert(updates == elapsed * 60 / 1000000000);
        assert(scheduled == elapsed * rates[i] / 1000000000);
        assert(batch.interpolation_numerator == elapsed * 60 % 1000000000);
        printf("%u FPS target: %llu simulation steps, %llu presentation intervals, "
               "%llu presentation batches.\n", rates[i], (unsigned long long)updates,
               (unsigned long long)scheduled, (unsigned long long)presentation_batches);

        const uint32_t phase = clock.timing.simulation_phase;
        assert(host_frame_timing_win32_rebase(&clock));
        assert(clock.timing.simulation_phase == phase && clock.remainder == 0);
        host_frame_timing_win32_close(&clock);
        assert(host_frame_timing_win32_next(&clock, &batch) == HOST_FRAME_WAIT_ERROR);
    }

    struct host_frame_timing_win32 clock = {0};
    struct host_frame_batch batch;
    assert(host_frame_timing_win32_open(&clock, 60, 60));
    const uint64_t before_gap = clock.last_counter;
    Sleep(4500);
    assert(host_frame_timing_win32_next(&clock, &batch) == HOST_FRAME_WAIT_REBASE);
    assert(clock.last_counter == before_gap && clock.timing.simulation_phase == 0);
    assert(host_frame_timing_win32_rebase(&clock));
    MSG message;
    PeekMessageW(&message, NULL, 0, 0, PM_NOREMOVE); /* Create this thread's message queue. */
    DWORD window_thread = GetCurrentThreadId();
    const uint64_t wait_start = clock.last_counter;
    HANDLE worker = CreateThread(NULL, 0, post_quit, &window_thread, 0, NULL);
    assert(worker);
    enum host_frame_wait_result result;
    do {
        result = host_frame_timing_win32_next(&clock, &batch);
    } while (result == HOST_FRAME_WAIT_BATCH && clock.last_counter - wait_start < 2 * clock.frequency);
    assert(result == HOST_FRAME_WAIT_MESSAGE);
    assert(PeekMessageW(&message, NULL, WM_QUIT, WM_QUIT, PM_REMOVE));
    assert(message.message == WM_QUIT && message.wParam == 37);
    assert(WaitForSingleObject(worker, 2000) == WAIT_OBJECT_0);
    DWORD status;
    assert(GetExitCodeThread(worker, &status) && status == 0);
    CloseHandle(worker);
    host_frame_timing_win32_close(&clock);
    puts("Passed Win32 wait, phase preservation, long-gap recovery, teardown, and WM_QUIT checks.");
    return 0;
}
