#include "jp_native_window_statistics.h"

int jp_window_query_statistics(struct jp_window *window, struct jp_window_statistics *out,
                               struct jp_gpu_failure *failure)
{
    if (!valid_window(window) || !out)
        return fail(failure, JP_GPU_ARGUMENT, 0, E_INVALIDARG);

    DXGI_FRAME_STATISTICS stats;
    HRESULT hr = IDXGISwapChain_GetFrameStatistics(window->swap, &stats);
    if (hr == DXGI_ERROR_FRAME_STATISTICS_DISJOINT)
        return fail(failure, JP_WINDOW_STATISTICS_DISJOINT, 0, hr);
    if (FAILED(hr)) return fail(failure, JP_GPU_API, 0, hr);

    UINT submitted = 0;
    hr = IDXGISwapChain_GetLastPresentCount(window->swap, &submitted);
    if (FAILED(hr)) return fail(failure, JP_GPU_API, 0, hr);

    *out = (struct jp_window_statistics){submitted, stats.PresentCount,
                                        stats.PresentRefreshCount, stats.SyncRefreshCount,
                                        stats.SyncQPCTime.QuadPart};
    return fail(failure, JP_GPU_OK, 0, S_OK);
}
