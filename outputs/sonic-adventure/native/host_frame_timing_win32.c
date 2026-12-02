#include "host_frame_timing_win32.h"

#define NS_PER_SECOND UINT64_C(1000000000)

int host_frame_timing_win32_open(struct host_frame_timing_win32 *clock,
                                 uint32_t simulation_hz, uint32_t presentation_hz)
{
    LARGE_INTEGER frequency;
    struct host_frame_timing_win32 next = {0};
    if (!clock || clock->timer ||
        !host_frame_timing_init(&next.timing, simulation_hz, presentation_hz) ||
        !QueryPerformanceFrequency(&frequency) || frequency.QuadPart <= 0 ||
        (uint64_t)frequency.QuadPart > UINT64_MAX / (NS_PER_SECOND + 1)) {
        return 0;
    }

    next.frequency = (uint64_t)frequency.QuadPart;
    next.timer = CreateWaitableTimerExW(NULL, NULL, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,
                                       TIMER_MODIFY_STATE | SYNCHRONIZE);
    if (!next.timer) {
        next.timer = CreateWaitableTimerExW(NULL, NULL, 0, TIMER_MODIFY_STATE | SYNCHRONIZE);
    }
    if (!next.timer) {
        return 0;
    }
    if (!host_frame_timing_win32_rebase(&next)) {
        host_frame_timing_win32_close(&next);
        return 0;
    }

    *clock = next;
    return 1;
}

void host_frame_timing_win32_close(struct host_frame_timing_win32 *clock)
{
    if (clock && clock->timer) {
        CloseHandle(clock->timer);
        *clock = (struct host_frame_timing_win32){0};
    }
}

int host_frame_timing_win32_rebase(struct host_frame_timing_win32 *clock)
{
    LARGE_INTEGER counter;
    if (!clock || !clock->timer || !QueryPerformanceCounter(&counter) || counter.QuadPart < 0) {
        return 0;
    }

    clock->last_counter = (uint64_t)counter.QuadPart;
    clock->remainder = 0;
    return 1;
}

static uint64_t until_next_interval(uint32_t rate, uint32_t phase)
{
    return (NS_PER_SECOND - phase + rate - 1) / rate;
}

enum host_frame_wait_result host_frame_timing_win32_next(
    struct host_frame_timing_win32 *clock, struct host_frame_batch *batch)
{
    if (!clock || !clock->timer || !batch) {
        return HOST_FRAME_WAIT_ERROR;
    }

    for (;;) {
        MSG message;
        if (PeekMessageW(&message, NULL, 0, 0, PM_NOREMOVE)) {
            return HOST_FRAME_WAIT_MESSAGE;
        }

        LARGE_INTEGER counter;
        if (!QueryPerformanceCounter(&counter) || counter.QuadPart < 0 ||
            (uint64_t)counter.QuadPart < clock->last_counter) {
            return HOST_FRAME_WAIT_ERROR;
        }
        const uint64_t delta = (uint64_t)counter.QuadPart - clock->last_counter;
        const uint64_t seconds = delta / clock->frequency;
        if (seconds > UINT32_MAX / NS_PER_SECOND) {
            return HOST_FRAME_WAIT_REBASE;
        }

        const uint64_t fraction = delta % clock->frequency * NS_PER_SECOND + clock->remainder;
        const uint64_t elapsed = seconds * NS_PER_SECOND + fraction / clock->frequency;
        if (elapsed > UINT32_MAX) {
            return HOST_FRAME_WAIT_REBASE;
        }

        struct host_frame_batch next;
        if (!host_frame_timing_advance(&clock->timing, (uint32_t)elapsed, &next)) {
            return HOST_FRAME_WAIT_ERROR;
        }
        clock->last_counter = (uint64_t)counter.QuadPart;
        clock->remainder = fraction % clock->frequency;
        if (next.simulation_steps || next.presentation_intervals) {
            *batch = next;
            return HOST_FRAME_WAIT_BATCH;
        }

        const uint64_t simulation = until_next_interval(clock->timing.simulation_hz,
                                                        clock->timing.simulation_phase);
        const uint64_t presentation = until_next_interval(clock->timing.presentation_hz,
                                                          clock->timing.presentation_phase);
        const uint64_t ns = simulation < presentation ? simulation : presentation;
        LARGE_INTEGER due;
        due.QuadPart = -(LONGLONG)((ns + 99) / 100);
        if (!SetWaitableTimer(clock->timer, &due, 0, NULL, NULL, FALSE)) {
            return HOST_FRAME_WAIT_ERROR;
        }

        const DWORD wake = MsgWaitForMultipleObjectsEx(1, &clock->timer, INFINITE,
                                                       QS_ALLINPUT, MWMO_INPUTAVAILABLE);
        if (wake != WAIT_OBJECT_0 && wake != WAIT_OBJECT_0 + 1) {
            return HOST_FRAME_WAIT_ERROR;
        }
    }
}
