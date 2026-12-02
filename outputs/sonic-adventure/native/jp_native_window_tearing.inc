/* Inserted after the base window declarations in the authored renderer. */
#include <dxgi1_5.h>
#include "jp_native_window_tearing.h"

static UINT supported_tearing_flag(IDXGIFactory *factory)
{
    IDXGIFactory5 *modern = NULL;
    HRESULT hr = IDXGIFactory_QueryInterface(factory, &IID_IDXGIFactory5, (void **)&modern);
    if (FAILED(hr)) return 0;
    BOOL allowed = FALSE;
    hr = IDXGIFactory5_CheckFeatureSupport(modern, DXGI_FEATURE_PRESENT_ALLOW_TEARING,
                                          &allowed, sizeof allowed);
    IDXGIFactory5_Release(modern);
    return SUCCEEDED(hr) && allowed ? DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING : 0;
}

static UINT tearing_present_flag(const struct jp_window *window, unsigned interval)
{
    return interval == 0 && (window->swap_flags & DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING)
           ? DXGI_PRESENT_ALLOW_TEARING : 0;
}
