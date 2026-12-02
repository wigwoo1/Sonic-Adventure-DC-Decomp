/* Authored GPU resampling. Appended ahead of the shared aspect implementation. */
#include "jp_native_scaled_window.h"

struct scale_parameters {
    uint32_t origin[2], input[2], output[2], padding[2];
};

static const char scale_shader[] =
    "cbuffer Scale : register(b0) { uint2 origin; uint2 inputSize; uint2 outputSize; uint2 pad; };\n"
    "Texture2D<float4> scene : register(t0);\n"
    "float4 scaleVertex(uint id : SV_VertexID) : SV_POSITION {\n"
    "    return float4(id == 1 ? 3 : -1, id == 2 ? -3 : 1, 0, 1);\n"
    "}\n"
    "float4 scalePixel(float4 position : SV_POSITION) : SV_TARGET {\n"
    "    uint2 pixel = uint2(position.xy) - origin;\n"
    "    uint2 texel = ((pixel * 2 + 1) * inputSize) / (outputSize * 2);\n"
    "    return scene.Load(int3(texel, 0));\n"
    "}\n";

static HRESULT load_scale_shaders(struct jp_gpu *gpu)
{
    if (gpu->scale_vs && gpu->scale_ps) {
        return S_OK;
    }

    ID3DBlob *vs = NULL, *ps = NULL;
    ID3D11VertexShader *vertex = NULL;
    ID3D11PixelShader *pixel = NULL;
    const UINT flags = D3DCOMPILE_ENABLE_STRICTNESS | D3DCOMPILE_WARNINGS_ARE_ERRORS;
    HRESULT hr = D3DCompile(scale_shader, sizeof(scale_shader) - 1, "render_scale", NULL, NULL,
                            "scaleVertex", "vs_5_0", flags, 0, &vs, NULL);
    if (SUCCEEDED(hr)) {
        hr = D3DCompile(scale_shader, sizeof(scale_shader) - 1, "render_scale", NULL, NULL,
                        "scalePixel", "ps_5_0", flags, 0, &ps, NULL);
    }
    if (SUCCEEDED(hr)) {
        hr = ID3D11Device_CreateVertexShader(gpu->device, ID3D10Blob_GetBufferPointer(vs),
                                           ID3D10Blob_GetBufferSize(vs), NULL, &vertex);
    }
    if (SUCCEEDED(hr)) {
        hr = ID3D11Device_CreatePixelShader(gpu->device, ID3D10Blob_GetBufferPointer(ps),
                                          ID3D10Blob_GetBufferSize(ps), NULL, &pixel);
    }
    if (vs) ID3D10Blob_Release(vs);
    if (ps) ID3D10Blob_Release(ps);
    if (SUCCEEDED(hr)) {
        gpu->scale_vs = vertex;
        gpu->scale_ps = pixel;
    } else if (vertex) {
        ID3D11VertexShader_Release(vertex);
    }
    return hr;
}

static HRESULT composite_scale(struct jp_gpu *gpu, ID3D11Texture2D *target,
    ID3D11RenderTargetView *back, const struct jp_window_rect *rect, uint32_t width, uint32_t height)
{
    HRESULT hr = load_scale_shaders(gpu);
    if (FAILED(hr)) {
        return hr;
    }
    ID3D11ShaderResourceView *scene = NULL;
    hr = ID3D11Device_CreateShaderResourceView(gpu->device, (ID3D11Resource *)target, NULL, &scene);
    if (FAILED(hr)) {
        return hr;
    }
    const struct scale_parameters parameters = {
        {rect->x, rect->y}, {width, height}, {rect->width, rect->height}, {0, 0},
    };
    const D3D11_BUFFER_DESC desc = {
        .ByteWidth = sizeof(parameters), .Usage = D3D11_USAGE_IMMUTABLE,
        .BindFlags = D3D11_BIND_CONSTANT_BUFFER,
    };
    const D3D11_SUBRESOURCE_DATA data = {.pSysMem = &parameters};
    ID3D11Buffer *constant = NULL;
    hr = ID3D11Device_CreateBuffer(gpu->device, &desc, &data, &constant);
    if (SUCCEEDED(hr)) {
        const FLOAT black[4] = {0, 0, 0, 1};
        const D3D11_VIEWPORT viewport = {
            (FLOAT)rect->x, (FLOAT)rect->y, (FLOAT)rect->width, (FLOAT)rect->height, 0, 1,
        };
        ID3D11DeviceContext *context = gpu->context;
        ID3D11DeviceContext_ClearState(context);
        ID3D11DeviceContext_ClearRenderTargetView(context, back, black);
        ID3D11DeviceContext_OMSetRenderTargets(context, 1, &back, NULL);
        ID3D11DeviceContext_RSSetViewports(context, 1, &viewport);
        ID3D11DeviceContext_IASetPrimitiveTopology(context, D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        ID3D11DeviceContext_VSSetShader(context, gpu->scale_vs, NULL, 0);
        ID3D11DeviceContext_PSSetShader(context, gpu->scale_ps, NULL, 0);
        ID3D11DeviceContext_PSSetConstantBuffers(context, 0, 1, &constant);
        ID3D11DeviceContext_PSSetShaderResources(context, 0, 1, &scene);
        ID3D11DeviceContext_Draw(context, 3, 0);
        ID3D11DeviceContext_ClearState(context);
        ID3D11Buffer_Release(constant);
        hr = ID3D11Device_GetDeviceRemovedReason(gpu->device);
    }
    ID3D11ShaderResourceView_Release(scene);
    return hr;
}

int jp_window_render_aspect_frame(struct jp_window *window, uint64_t frame,
    const struct jp_gpu_config *settings, uint32_t aspect_width, uint32_t aspect_height,
    struct jp_window_rect *content, struct jp_gpu_report *report, struct jp_gpu_failure *failure)
{
    return jp_window_render_scaled_frame(window, frame, settings, aspect_width, aspect_height,
                                         100, content, report, failure);
}
