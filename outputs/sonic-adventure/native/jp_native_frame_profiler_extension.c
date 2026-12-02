#include "jp_native_frame_profiler.h"

#define PROFILE_SLOTS 8u

struct profile_queries {
    ID3D11Query *begin, *end, *disjoint;
};

struct jp_frame_profiler {
    ID3D11DeviceContext *context;
    DWORD thread;
    uint64_t head, tail;
    int active;
    struct profile_queries slots[PROFILE_SLOTS];
};

static int profiler_owner(const struct jp_frame_profiler *profiler)
{
    return profiler && profiler->thread == GetCurrentThreadId();
}

int jp_window_profiler_close(struct jp_frame_profiler *profiler)
{
    if (!profiler_owner(profiler)) return JP_GPU_ARGUMENT;
    if (profiler->active) {
        const struct profile_queries *slot = &profiler->slots[profiler->head % PROFILE_SLOTS];
        ID3D11DeviceContext_End(profiler->context, (ID3D11Asynchronous *)slot->disjoint);
    }
    for (unsigned i = 0; i < PROFILE_SLOTS; ++i) {
        struct profile_queries *slot = &profiler->slots[i];
        if (slot->begin) ID3D11Query_Release(slot->begin);
        if (slot->end) ID3D11Query_Release(slot->end);
        if (slot->disjoint) ID3D11Query_Release(slot->disjoint);
    }
    ID3D11DeviceContext_Release(profiler->context);
    free(profiler);
    return JP_GPU_OK;
}

int jp_window_profiler_open(struct jp_window *window, struct jp_frame_profiler **out)
{
    if (!valid_window(window) || !out) return JP_GPU_ARGUMENT;
    struct jp_frame_profiler *profiler = calloc(1, sizeof(*profiler));
    if (!profiler) return JP_GPU_ALLOCATION;
    profiler->thread = GetCurrentThreadId();
    profiler->context = window->gpu->context;
    ID3D11DeviceContext_AddRef(profiler->context);
    for (unsigned i = 0; i < PROFILE_SLOTS; ++i) {
        struct profile_queries *slot = &profiler->slots[i];
        const D3D11_QUERY_DESC timestamp = {D3D11_QUERY_TIMESTAMP, 0};
        const D3D11_QUERY_DESC disjoint = {D3D11_QUERY_TIMESTAMP_DISJOINT, 0};
        ID3D11Device *device = window->gpu->device;
        if (FAILED(ID3D11Device_CreateQuery(device, &timestamp, &slot->begin)) ||
            FAILED(ID3D11Device_CreateQuery(device, &timestamp, &slot->end)) ||
            FAILED(ID3D11Device_CreateQuery(device, &disjoint, &slot->disjoint))) {
            jp_window_profiler_close(profiler);
            return JP_GPU_API;
        }
    }
    *out = profiler;
    return JP_GPU_OK;
}

int jp_window_profiler_begin(struct jp_frame_profiler *profiler)
{
    if (!profiler_owner(profiler)) return JP_GPU_ARGUMENT;
    if (profiler->active || profiler->head == UINT64_MAX) return JP_GPU_STATE;
    if (profiler->head - profiler->tail == PROFILE_SLOTS) return JP_PROFILE_FULL;
    struct profile_queries *slot = &profiler->slots[profiler->head % PROFILE_SLOTS];
    ID3D11DeviceContext_Begin(profiler->context, (ID3D11Asynchronous *)slot->disjoint);
    ID3D11DeviceContext_End(profiler->context, (ID3D11Asynchronous *)slot->begin);
    profiler->active = 1;
    return JP_GPU_OK;
}

int jp_window_profiler_end(struct jp_frame_profiler *profiler)
{
    if (!profiler_owner(profiler)) return JP_GPU_ARGUMENT;
    if (!profiler->active) return JP_GPU_STATE;
    struct profile_queries *slot = &profiler->slots[profiler->head % PROFILE_SLOTS];
    ID3D11DeviceContext_End(profiler->context, (ID3D11Asynchronous *)slot->end);
    ID3D11DeviceContext_End(profiler->context, (ID3D11Asynchronous *)slot->disjoint);
    profiler->active = 0;
    ++profiler->head;
    return JP_GPU_OK;
}

int jp_window_profiler_poll(struct jp_frame_profiler *profiler, struct jp_gpu_sample *out)
{
    if (!profiler_owner(profiler) || !out) return JP_GPU_ARGUMENT;
    if (profiler->tail == profiler->head) return JP_PROFILE_PENDING;
    struct profile_queries *slot = &profiler->slots[profiler->tail % PROFILE_SLOTS];
    const UINT flags = D3D11_ASYNC_GETDATA_DONOTFLUSH;
    D3D11_QUERY_DATA_TIMESTAMP_DISJOINT timebase = {0};
    struct jp_gpu_sample sample = {.sequence = profiler->tail + 1};
    HRESULT hr = ID3D11DeviceContext_GetData(profiler->context, (ID3D11Asynchronous *)slot->disjoint,
                                           &timebase, sizeof(timebase), flags);
    if (hr == S_OK) {
        hr = ID3D11DeviceContext_GetData(profiler->context, (ID3D11Asynchronous *)slot->begin,
                                      &sample.begin, sizeof(sample.begin), flags);
    }
    if (hr == S_OK) {
        hr = ID3D11DeviceContext_GetData(profiler->context, (ID3D11Asynchronous *)slot->end,
                                      &sample.end, sizeof(sample.end), flags);
    }
    if (hr == S_FALSE) return JP_PROFILE_PENDING;
    if (FAILED(hr)) return JP_GPU_API;
    sample.frequency = timebase.Frequency;
    sample.timing_valid = !timebase.Disjoint && sample.frequency && sample.end >= sample.begin;
    *out = sample;
    ++profiler->tail;
    return JP_GPU_OK;
}

int jp_window_profiler_flush(struct jp_frame_profiler *profiler)
{
    if (!profiler_owner(profiler)) return JP_GPU_ARGUMENT;
    if (profiler->active) return JP_GPU_STATE;
    ID3D11DeviceContext_Flush(profiler->context);
    return JP_GPU_OK;
}
