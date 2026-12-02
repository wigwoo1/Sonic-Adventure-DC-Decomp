/* Appended to the authored direct-window renderer. */
#include "jp_native_aspect_window.h"

int jp_window_render_aspect_frame(struct jp_window *window, uint64_t frame,
    const struct jp_gpu_config *settings, uint32_t aspect_width, uint32_t aspect_height,
    struct jp_window_rect *content, struct jp_gpu_report *report, struct jp_gpu_failure *failure)
{
    if (!valid_window(window) || !settings || !content || !report ||
        ((aspect_width == 0) != (aspect_height == 0))) {
        return fail(failure, JP_GPU_ARGUMENT, 0, E_INVALIDARG);
    }

    struct jp_window_rect rect = {0, 0, window->width, window->height};
    const uint64_t width_at_height = (uint64_t)rect.height * aspect_width;
    const uint64_t height_at_width = (uint64_t)rect.width * aspect_height;
    if (width_at_height > height_at_width) {
        rect.height = (uint32_t)(height_at_width / aspect_width);
        rect.y = (window->height - rect.height) / 2;
    } else if (width_at_height < height_at_width) {
        rect.width = (uint32_t)(width_at_height / aspect_height);
        rect.x = (window->width - rect.width) / 2;
    }
    if (!rect.width || !rect.height) {
        return fail(failure, JP_GPU_ARGUMENT, 0, E_INVALIDARG);
    }

    if (rect.width == window->width && rect.height == window->height) {
        const int code = jp_window_render_configured_frame(window, frame, settings, report, failure);
        if (!code) {
            *content = rect;
        }
        return code;
    }

    const size_t target_bytes = (size_t)rect.width * rect.height * 4;
    if (settings->budget <= target_bytes) {
        return fail(failure, JP_GPU_BUDGET, 0, E_OUTOFMEMORY);
    }

    struct jp_gpu *gpu = window->gpu;
    const D3D11_TEXTURE2D_DESC desc = {
        .Width = rect.width, .Height = rect.height, .MipLevels = 1, .ArraySize = 1,
        .Format = DXGI_FORMAT_R8G8B8A8_UNORM, .SampleDesc = {1, 0},
        .Usage = D3D11_USAGE_DEFAULT, .BindFlags = D3D11_BIND_RENDER_TARGET,
    };
    ID3D11Texture2D *target = NULL;
    ID3D11Texture2D *back = NULL;
    ID3D11RenderTargetView *back_view = NULL;
    HRESULT hr = ID3D11Device_CreateTexture2D(gpu->device, &desc, NULL, &target);
    if (SUCCEEDED(hr)) {
        hr = IDXGISwapChain_GetBuffer(window->swap, 0, &IID_ID3D11Texture2D, (void **)&back);
    }
    if (SUCCEEDED(hr)) {
        hr = ID3D11Device_CreateRenderTargetView(gpu->device, (ID3D11Resource *)back, NULL, &back_view);
    }

    int code;
    if (FAILED(hr)) {
        code = fail(failure, JP_GPU_API, 0, hr);
    } else {
        struct jp_gpu_config config = *settings;
        config.width = rect.width;
        config.height = rect.height;
        config.budget -= target_bytes;
        struct jp_gpu_report result;
        code = gpu_render_frame(gpu, frame, &config, NULL, 0, &result, failure, target);
        if (!code) {
            const FLOAT black[4] = {0, 0, 0, 1};
            ID3D11DeviceContext_OMSetRenderTargets(gpu->context, 0, NULL, NULL);
            ID3D11DeviceContext_ClearRenderTargetView(gpu->context, back_view, black);
            ID3D11DeviceContext_CopySubresourceRegion(gpu->context, (ID3D11Resource *)back,
                0, rect.x, rect.y, 0, (ID3D11Resource *)target, 0, NULL);
            hr = ID3D11Device_GetDeviceRemovedReason(gpu->device);
            code = fail(failure, FAILED(hr) ? JP_GPU_API : JP_GPU_OK, 0, hr);
            if (!code) {
                result.accounted_payload_bytes += target_bytes;
                *report = result;
                *content = rect;
            }
        }
    }

    if (back_view) ID3D11RenderTargetView_Release(back_view);
    if (back) ID3D11Texture2D_Release(back);
    if (target) ID3D11Texture2D_Release(target);
    return code;
}
