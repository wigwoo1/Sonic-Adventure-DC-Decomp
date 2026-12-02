#include "jp_native_window_waitable.h"

static HRESULT open_frame_wait_handle(struct jp_window *window)
{
    IDXGISwapChain2 *modern = NULL;
    HRESULT hr = IDXGISwapChain_QueryInterface(window->swap, &IID_IDXGISwapChain2, (void **)&modern);
    if (FAILED(hr)) return hr;
    hr = IDXGISwapChain2_SetMaximumFrameLatency(modern, 1);
    if (SUCCEEDED(hr)) {
        window->frame_wait = IDXGISwapChain2_GetFrameLatencyWaitableObject(modern);
        if (!window->frame_wait) hr = E_FAIL;
    }
    IDXGISwapChain2_Release(modern);
    return hr;
}
