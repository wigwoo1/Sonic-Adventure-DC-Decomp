#include "jp_native_window_route.h"

static HRESULT route_adapter_outputs(IDXGIAdapter *adapter, HMONITOR monitor,
                                     struct jp_window_route *route)
{
    for (UINT index = 0; ; ++index) {
        IDXGIOutput *output = NULL;
        HRESULT hr = IDXGIAdapter_EnumOutputs(adapter, index, &output);
        if (hr == DXGI_ERROR_NOT_FOUND) return S_OK;
        if (FAILED(hr)) return hr;
        DXGI_OUTPUT_DESC desc;
        hr = IDXGIOutput_GetDesc(output, &desc);
        IDXGIOutput_Release(output);
        if (FAILED(hr)) return hr;
        if (desc.AttachedToDesktop && desc.Monitor == monitor) {
            DXGI_ADAPTER_DESC owner;
            hr = IDXGIAdapter_GetDesc(adapter, &owner);
            if (FAILED(hr)) return hr;
            ++route->output_matches;
            route->output_luid_low = owner.AdapterLuid.LowPart;
            route->output_luid_high = owner.AdapterLuid.HighPart;
            memcpy(route->output_adapter, owner.Description, sizeof route->output_adapter);
        }
    }
}

static HRESULT route_find_output(IDXGIFactory *factory, HMONITOR monitor,
                                 struct jp_window_route *route)
{
    for (UINT index = 0; ; ++index) {
        IDXGIAdapter *adapter = NULL;
        HRESULT hr = IDXGIFactory_EnumAdapters(factory, index, &adapter);
        if (hr == DXGI_ERROR_NOT_FOUND) return S_OK;
        if (FAILED(hr)) return hr;
        hr = route_adapter_outputs(adapter, monitor, route);
        IDXGIAdapter_Release(adapter);
        if (FAILED(hr)) return hr;
    }
}

int jp_window_query_route(struct jp_window *window, struct jp_window_route *out,
                          struct jp_gpu_failure *failure)
{
    if (!valid_window(window) || !out)
        return fail(failure, JP_GPU_ARGUMENT, 0, E_INVALIDARG);

    HMONITOR monitor = MonitorFromWindow(window->handle, MONITOR_DEFAULTTONEAREST);
    MONITORINFOEXW info = {0};
    info.cbSize = sizeof info;
    if (!monitor || !GetMonitorInfoW(monitor, (MONITORINFO *)&info))
        return fail(failure, JP_GPU_API, 0, E_FAIL);

    struct jp_window_route route = {0};
    route.monitor_left = info.rcMonitor.left;
    route.monitor_top = info.rcMonitor.top;
    route.monitor_right = info.rcMonitor.right;
    route.monitor_bottom = info.rcMonitor.bottom;
    memcpy(route.monitor_name, info.szDevice, sizeof route.monitor_name);

    DXGI_SWAP_CHAIN_DESC swap;
    IDXGIDevice *device = NULL;
    IDXGIAdapter *adapter = NULL;
    IDXGIFactory *factory = NULL;
    DXGI_ADAPTER_DESC render;
    HRESULT hr = IDXGISwapChain_GetDesc(window->swap, &swap);
    if (FAILED(hr)) goto done;
    hr = IDXGISwapChain_GetDevice(window->swap, &IID_IDXGIDevice, (void **)&device);
    if (FAILED(hr)) goto done;
    hr = IDXGIDevice_GetAdapter(device, &adapter);
    if (FAILED(hr)) goto done;
    hr = IDXGIAdapter_GetDesc(adapter, &render);
    if (FAILED(hr)) goto done;
    hr = IDXGIAdapter_GetParent(adapter, &IID_IDXGIFactory, (void **)&factory);
    if (FAILED(hr)) goto done;
    hr = route_find_output(factory, monitor, &route);
    if (FAILED(hr)) goto done;

    route.backbuffer_width = swap.BufferDesc.Width;
    route.backbuffer_height = swap.BufferDesc.Height;
    route.render_luid_low = render.AdapterLuid.LowPart;
    route.render_luid_high = render.AdapterLuid.HighPart;
    memcpy(route.render_adapter, render.Description, sizeof route.render_adapter);
    if (route.output_matches != 1) {
        route.output_luid_low = 0;
        route.output_luid_high = 0;
        memset(route.output_adapter, 0, sizeof route.output_adapter);
    }
    *out = route;

done:
    if (factory) IDXGIFactory_Release(factory);
    if (adapter) IDXGIAdapter_Release(adapter);
    if (device) IDXGIDevice_Release(device);
    return fail(failure, FAILED(hr) ? JP_GPU_API : JP_GPU_OK, 0, hr);
}
