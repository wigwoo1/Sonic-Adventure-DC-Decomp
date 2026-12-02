/* Texture output preparation, included after the renderer's budget helper. */
static unsigned quality_axis(unsigned input, unsigned numerator, unsigned denominator)
{
    const unsigned result = input * numerator / denominator;
    return result ? result : 1;
}

static unsigned quality_min(unsigned a, unsigned b)
{
    return a < b ? a : b;
}

/* Integrate each output cell over the exact source area. Coordinates use
 * integer units of 1/destination-width and 1/destination-height source pixels. */
static void quality_box_rgba(const unsigned char *src, unsigned sw, unsigned sh,
                             unsigned char *dst, unsigned dw, unsigned dh)
{
    const uint64_t area = (uint64_t)sw * sh;
    for (unsigned y = 0; y < dh; ++y) {
        const unsigned top = y * sh, bottom = (y + 1) * sh;
        for (unsigned x = 0; x < dw; ++x) {
            const unsigned left = x * sw, right = (x + 1) * sw;
            uint64_t sums[4] = {0};
            for (unsigned sy = top / dh; sy * dh < bottom; ++sy) {
                const unsigned h = quality_min(bottom, (sy + 1) * dh) -
                    (top > sy * dh ? top : sy * dh);
                for (unsigned sx = left / dw; sx * dw < right; ++sx) {
                    const unsigned w = quality_min(right, (sx + 1) * dw) -
                        (left > sx * dw ? left : sx * dw);
                    const unsigned char *sample = src + ((size_t)sy * sw + sx) * 4;
                    for (unsigned channel = 0; channel < 4; ++channel) {
                        sums[channel] += (uint64_t)sample[channel] * w * h;
                    }
                }
            }
            for (unsigned channel = 0; channel < 4; ++channel) {
                *dst++ = (unsigned char)((sums[channel] + area / 2) / area);
            }
        }
    }
}

static HRESULT quality_texture_pixels(const struct jp_gpu_config *cfg, uint32_t tsp, uint32_t tcw,
    const void *src, size_t source_bytes, unsigned percent, size_t *cost, int *code,
    D3D11_TEXTURE2D_DESC *desc, D3D11_SUBRESOURCE_DATA *data, unsigned char **out_pixels,
    size_t *decoded_texels, size_t *uploaded_texels)
{
    struct jp_texel_level levels[11];
    unsigned original_count = 1;
    for (unsigned i = 0; i < original_count; ++i) {
        if (jp_texel_describe(tsp, tcw, i, cfg->stride_pixels, &levels[i]) ||
            levels[i].required_source_bytes > source_bytes) {
            *code = JP_GPU_TEXTURE;
            return E_INVALIDARG;
        }
        original_count = levels[0].mip_count;
    }

    const unsigned base_width = quality_axis(levels[0].width, percent, 100);
    const unsigned base_height = quality_axis(levels[0].height, percent, 100);
    const int reduced = base_width != levels[0].width || base_height != levels[0].height;
    unsigned count = 0, widths[11], heights[11];
    size_t total = 0, decoded = 0;
    for (unsigned i = 0; i < original_count; ++i) {
        widths[i] = quality_axis(base_width, 1, 1u << i);
        heights[i] = quality_axis(base_height, 1, 1u << i);
        total += (size_t)widths[i] * heights[i] * 4;
        decoded += levels[i].rgba_bytes / 4;
        ++count;
        if (widths[i] == 1 && heights[i] == 1) {
            break;
        }
    }

    const size_t scratch_bytes = reduced ? levels[0].rgba_bytes : 0;
    if (!account(cost, total, 2, cfg->budget) || !account(cost, scratch_bytes, 1, cfg->budget)) {
        *code = JP_GPU_BUDGET;
        return E_OUTOFMEMORY;
    }
    unsigned char *pixels = malloc(total + scratch_bytes);
    if (!pixels) {
        *code = JP_GPU_ALLOCATION;
        return E_OUTOFMEMORY;
    }

    size_t at = 0;
    for (unsigned i = 0; i < count; ++i) {
        unsigned char *output = pixels + at;
        unsigned char *decode = reduced ? pixels + total : output;
        struct jp_texel_level level;
        if (jp_texel_decode(tsp, tcw, i, cfg->stride_pixels, src, source_bytes, cfg->palette,
                            cfg->palette_entries, decode, levels[i].rgba_bytes, &level)) {
            free(pixels);
            *code = JP_GPU_TEXTURE;
            return E_INVALIDARG;
        }
        if (reduced) {
            quality_box_rgba(decode, levels[i].width, levels[i].height, output, widths[i], heights[i]);
        }
        data[i] = (D3D11_SUBRESOURCE_DATA){output, widths[i] * 4, 0};
        at += (size_t)widths[i] * heights[i] * 4;
    }

    *desc = (D3D11_TEXTURE2D_DESC){.Width = base_width, .Height = base_height, .MipLevels = count,
                                .ArraySize = 1};
    *out_pixels = pixels;
    *decoded_texels = decoded;
    *uploaded_texels = total / 4;
    return S_OK;
}
