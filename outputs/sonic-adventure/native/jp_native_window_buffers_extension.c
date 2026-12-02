#include "jp_native_window_buffers.h"

int jp_window_open_with_buffers(struct jp_gpu *gpu, unsigned width, unsigned height, int visible,
                                unsigned buffers, struct jp_window **out, struct jp_gpu_failure *failure)
{
    if (buffers < 2 || buffers > 3)
        return fail(failure, JP_GPU_ARGUMENT, 0, E_INVALIDARG);
    return window_open_mode(gpu, width, height, visible, 0, 0, buffers, out, failure);
}

int jp_window_get_buffer_count(struct jp_window *window, unsigned *out, struct jp_gpu_failure *failure)
{
    if (!valid_window(window) || !out)
        return fail(failure, JP_GPU_ARGUMENT, 0, E_INVALIDARG);
    DXGI_SWAP_CHAIN_DESC info;
    HRESULT hr = IDXGISwapChain_GetDesc(window->swap, &info);
    if (FAILED(hr)) return fail(failure, JP_GPU_API, 0, hr);
    *out = info.BufferCount;
    return fail(failure, JP_GPU_OK, 0, S_OK);
}
