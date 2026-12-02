#include "jp_native_try_present.h"

int jp_window_try_present(struct jp_window *window, struct jp_gpu_failure *failure)
{
    if (!valid_window(window)) return fail(failure, JP_GPU_ARGUMENT, 0, E_INVALIDARG);
    const HRESULT status = IDXGISwapChain_Present(window->swap, 0, DXGI_PRESENT_DO_NOT_WAIT);
    if (status == DXGI_ERROR_WAS_STILL_DRAWING) return fail(failure, JP_PRESENT_BUSY, 0, status);
    if (status == DXGI_STATUS_OCCLUDED) return fail(failure, JP_PRESENT_OCCLUDED, 0, status);
    if (FAILED(status)) return fail(failure, JP_GPU_API, 0, status);
    ++window->presented;
    return fail(failure, JP_GPU_OK, 0, status);
}
