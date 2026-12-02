/* Optional RGBA replacement, included after the scene texture quality helpers. */
static const struct jp_hd_texture *find_hd_texture(const struct jp_gpu *gpu, uint32_t word)
{
    size_t low = 0, high = gpu->hd_count;
    while (low < high) {
        const size_t middle = low + (high - low) / 2;
        if (gpu->hd_textures[middle].surface_word < word) {
            low = middle + 1;
        } else {
            high = middle;
        }
    }
    return low < gpu->hd_count && gpu->hd_textures[low].surface_word == word ?
        &gpu->hd_textures[low] : NULL;
}

static HRESULT hd_texture_pixels(const struct jp_gpu_config *cfg, uint32_t tsp, uint32_t tcw,
    size_t source_bytes, const struct jp_hd_texture *hd, unsigned percent, size_t *cost, int *code,
    D3D11_TEXTURE2D_DESC *desc, D3D11_SUBRESOURCE_DATA *data, unsigned char **out_pixels,
    size_t *uploaded_texels)
{
    struct jp_texel_level original;
    if (jp_texel_describe(tsp, tcw, 0, cfg->stride_pixels, &original) ||
        original.required_source_bytes > source_bytes || hd->width < original.width ||
        hd->height < original.height || hd->width * original.height != hd->height * original.width) {
        *code = JP_GPU_TEXTURE;
        return E_INVALIDARG;
    }

    const unsigned width = quality_axis(hd->width, percent, 100);
    const unsigned height = quality_axis(hd->height, percent, 100);
    const int generate_mips = original.mip_count > 1;
    size_t total = (size_t)width * height * 4;
    unsigned count = 1;
    for (unsigned w = width, h = height; generate_mips && (w > 1 || h > 1);) {
        w = quality_axis(w, 1, 2);
        h = quality_axis(h, 1, 2);
        total += (size_t)w * h * 4;
        ++count;
    }
    if (!account(cost, total, 2, cfg->budget)) {
        *code = JP_GPU_BUDGET;
        return E_OUTOFMEMORY;
    }
    unsigned char *pixels = malloc(total);
    if (!pixels) {
        *code = JP_GPU_ALLOCATION;
        return E_OUTOFMEMORY;
    }

    if (width == hd->width && height == hd->height) {
        memcpy(pixels, hd->rgba, hd->bytes);
    } else {
        quality_box_rgba(hd->rgba, hd->width, hd->height, pixels, width, height);
    }
    data[0] = (D3D11_SUBRESOURCE_DATA){pixels, width * 4, 0};
    size_t at = (size_t)width * height * 4;
    unsigned prior_width = width, prior_height = height;
    for (unsigned i = 1; i < count; ++i) {
        const unsigned w = quality_axis(prior_width, 1, 2);
        const unsigned h = quality_axis(prior_height, 1, 2);
        quality_box_rgba(data[i - 1].pSysMem, prior_width, prior_height, pixels + at, w, h);
        data[i] = (D3D11_SUBRESOURCE_DATA){pixels + at, w * 4, 0};
        at += (size_t)w * h * 4;
        prior_width = w;
        prior_height = h;
    }

    *desc = (D3D11_TEXTURE2D_DESC){.Width = width, .Height = height, .MipLevels = count, .ArraySize = 1};
    *out_pixels = pixels;
    *uploaded_texels = total / 4;
    return S_OK;
}
