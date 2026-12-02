/* Two reusable, single-sampled scratch textures for the immediate context. */
enum target_kind { TARGET_COLOR, TARGET_DEPTH };

struct target_slot {
    ID3D11Texture2D *texture;
    UINT width, height, bind_flags;
    DXGI_FORMAT format;
    size_t bytes;
};

struct target_pool {
    struct target_slot slots[2];
    size_t budget;
    struct jp_target_pool_stats counts;
};

static void release_target_slot(struct target_pool *pool, struct target_slot *slot)
{
    if (!slot->texture) return;
    ID3D11Texture2D_Release(slot->texture);
    pool->counts.retained_bytes -= slot->bytes;
    --pool->counts.retained_targets;
    *slot = (struct target_slot){0};
}

static void close_target_pool(struct jp_gpu *gpu)
{
    struct target_pool *pool = gpu->target_pool;
    if (!pool) return;
    release_target_slot(pool, &pool->slots[TARGET_COLOR]);
    release_target_slot(pool, &pool->slots[TARGET_DEPTH]);
    free(pool);
    gpu->target_pool = NULL;
}

static HRESULT acquire_target(struct jp_gpu *gpu, enum target_kind kind,
                              const D3D11_TEXTURE2D_DESC *desc, ID3D11Texture2D **out)
{
    struct target_pool *pool = gpu->target_pool;
    if (!pool) return ID3D11Device_CreateTexture2D(gpu->device, desc, NULL, out);

    struct target_slot *slot = &pool->slots[kind];
    if (slot->texture && slot->width == desc->Width && slot->height == desc->Height &&
        slot->format == desc->Format && slot->bind_flags == desc->BindFlags) {
        ID3D11Texture2D_AddRef(slot->texture);
        *out = slot->texture;
        if (kind == TARGET_COLOR) ++pool->counts.color_hits;
        else ++pool->counts.depth_hits;
        return S_OK;
    }

    const HRESULT status = ID3D11Device_CreateTexture2D(gpu->device, desc, NULL, out);
    if (FAILED(status)) return status;
    if (kind == TARGET_COLOR) ++pool->counts.color_creations;
    else ++pool->counts.depth_creations;

    release_target_slot(pool, slot);
    const size_t bytes = (size_t)desc->Width * desc->Height * 4;
    if (bytes <= pool->budget - pool->counts.retained_bytes) {
        ID3D11Texture2D_AddRef(*out);
        *slot = (struct target_slot){*out, desc->Width, desc->Height, desc->BindFlags, desc->Format, bytes};
        pool->counts.retained_bytes += bytes;
        ++pool->counts.retained_targets;
    }
    return status;
}
