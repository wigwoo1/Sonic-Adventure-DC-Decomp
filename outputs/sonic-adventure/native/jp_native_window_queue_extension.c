#include "jp_native_window_queue.h"

int jp_window_set_queue_limit(struct jp_window *window, unsigned limit,
                              struct jp_gpu_failure *failure)
{
    if (!valid_window(window) || limit > 16)
        return fail(failure, JP_GPU_ARGUMENT, 0, E_INVALIDARG);

    IDXGIDevice1 *device = NULL;
    HRESULT hr = IDXGISwapChain_GetDevice(window->swap, &IID_IDXGIDevice1, (void **)&device);
    if (SUCCEEDED(hr)) {
        hr = IDXGIDevice1_SetMaximumFrameLatency(device, limit);
        IDXGIDevice1_Release(device);
    }
    return fail(failure, FAILED(hr) ? JP_GPU_API : JP_GPU_OK, 0, hr);
}

int jp_window_get_queue_limit(struct jp_window *window, unsigned *limit,
                              struct jp_gpu_failure *failure)
{
    if (!valid_window(window) || !limit)
        return fail(failure, JP_GPU_ARGUMENT, 0, E_INVALIDARG);

    UINT current = 0;
    IDXGIDevice1 *device = NULL;
    HRESULT hr = IDXGISwapChain_GetDevice(window->swap, &IID_IDXGIDevice1, (void **)&device);
    if (SUCCEEDED(hr)) {
        hr = IDXGIDevice1_GetMaximumFrameLatency(device, &current);
        IDXGIDevice1_Release(device);
    }
    if (SUCCEEDED(hr)) *limit = current;
    return fail(failure, FAILED(hr) ? JP_GPU_API : JP_GPU_OK, 0, hr);
}
