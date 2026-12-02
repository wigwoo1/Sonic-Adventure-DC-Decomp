/* Authored bounded cache of immutable scene textures and their samplers. */
#define TEXTURE_CACHE_CAPACITY 32

struct texture_cache_key {
    uint32_t tsp, layout, stride, percent, hd_width, hd_height;
    const void *source, *hd, *palette;
    size_t source_size, hd_size, palette_size;
};

struct texture_cache_entry {
    struct texture_cache_key key;
    unsigned char *copy;
    size_t payload, render_charge;
    uint64_t stamp;
    ID3D11ShaderResourceView *view;
    ID3D11SamplerState *sampler;
};

struct texture_cache {
    struct texture_cache_entry slots[TEXTURE_CACHE_CAPACITY];
    struct jp_texture_cache_stats stats;
    size_t budget;
    uint64_t stamp;
};

static void evict_texture(struct texture_cache *cache, struct texture_cache_entry *entry)
{
    if (!entry->view) return;
    ID3D11ShaderResourceView_Release(entry->view);
    ID3D11SamplerState_Release(entry->sampler);
    free(entry->copy);
    cache->stats.payload_bytes -= entry->payload;
    --cache->stats.entries;
    *entry = (struct texture_cache_entry){0};
}

static void close_texture_cache(struct jp_gpu *gpu)
{
    struct texture_cache *cache = gpu->texture_cache;
    if (cache) {
        for (unsigned i = 0; i < TEXTURE_CACHE_CAPACITY; ++i) {
            evict_texture(cache, &cache->slots[i]);
        }
        free(cache);
        gpu->texture_cache = NULL;
    }
}

static int texture_cache_key(struct texture_cache_key *key, const struct jp_gpu_config *cfg,
    uint32_t tsp, uint32_t tcw, const void *src, size_t bytes,
    const struct jp_hd_texture *hd, unsigned percent)
{
    *key = (struct texture_cache_key){.tsp = tsp, .layout = tcw & ~UINT32_C(0x1fffff),
                                    .stride = cfg->stride_pixels, .percent = percent,
                                    .source = src, .source_size = bytes};
    const unsigned format = (tcw >> 27) & 7;
    if (hd) {
        key->hd = hd->rgba;
        key->hd_size = hd->bytes;
        key->hd_width = hd->width;
        key->hd_height = hd->height;
    } else if (format == 5 || format == 6) {
        const unsigned count = format == 5 ? 16 : 256;
        const unsigned bank = format == 5 ? (tcw >> 21) & 63 : (tcw >> 25) & 3;
        if (!cfg->palette || cfg->palette_entries < (size_t)(bank + 1) * count) return 0;
        key->palette = cfg->palette + bank * count;
        key->palette_size = count * sizeof(uint32_t);
    }
    return 1;
}

static int matches_texture(const struct texture_cache_key *a, const struct texture_cache_key *b)
{
    return a->tsp == b->tsp && a->layout == b->layout && a->stride == b->stride &&
        a->percent == b->percent && a->hd_width == b->hd_width && a->hd_height == b->hd_height &&
        a->source_size == b->source_size && a->hd_size == b->hd_size && a->palette_size == b->palette_size &&
        !memcmp(a->source, b->source, a->source_size) &&
        (!a->hd_size || !memcmp(a->hd, b->hd, a->hd_size)) &&
        (!a->palette_size || !memcmp(a->palette, b->palette, a->palette_size));
}

static struct texture_cache_entry *lookup_texture(struct texture_cache *cache,
                                                   const struct texture_cache_key *key)
{
    for (unsigned i = 0; i < TEXTURE_CACHE_CAPACITY; ++i) {
        struct texture_cache_entry *entry = &cache->slots[i];
        if (entry->view && matches_texture(&entry->key, key)) {
            return entry;
        }
    }
    return NULL;
}

static struct texture_cache_entry *oldest_texture(struct texture_cache *cache)
{
    struct texture_cache_entry *oldest = &cache->slots[0];
    for (unsigned i = 1; i < TEXTURE_CACHE_CAPACITY; ++i) {
        struct texture_cache_entry *entry = &cache->slots[i];
        if (entry->view && (!oldest->view || entry->stamp < oldest->stamp)) oldest = entry;
    }
    return oldest;
}

static void retain_texture(struct texture_cache *cache, const struct texture_cache_key *key,
    struct draw_batch *batch, size_t render_charge, size_t gpu_bytes)
{
    size_t payload = 0;
    if (!account(&payload, key->source_size, 1, cache->budget) ||
        !account(&payload, key->hd_size, 1, cache->budget) ||
        !account(&payload, key->palette_size, 1, cache->budget)) return;
    const size_t copy_size = payload;
    if (!account(&payload, gpu_bytes, 1, cache->budget)) return;
    unsigned char *copy = malloc(copy_size);
    if (!copy) return; /* Rendering already owns a working texture. */

    struct texture_cache_key saved = *key;
    memcpy(copy, key->source, key->source_size);
    saved.source = copy;
    if (key->hd_size) {
        saved.hd = copy + key->source_size;
        memcpy((void *)saved.hd, key->hd, key->hd_size);
    }
    if (key->palette_size) {
        unsigned char *palette = copy + key->source_size + key->hd_size;
        memcpy(palette, key->palette, key->palette_size);
        saved.palette = palette;
    }

    while (cache->stats.entries == TEXTURE_CACHE_CAPACITY ||
           payload > cache->budget - cache->stats.payload_bytes) {
        evict_texture(cache, oldest_texture(cache));
    }
    for (unsigned i = 0; i < TEXTURE_CACHE_CAPACITY; ++i) {
        struct texture_cache_entry *entry = &cache->slots[i];
        if (entry->view) continue;
        ID3D11ShaderResourceView_AddRef(batch->texture);
        ID3D11SamplerState_AddRef(batch->sampler);
        *entry = (struct texture_cache_entry){saved, copy, payload, render_charge,
            ++cache->stamp, batch->texture, batch->sampler};
        cache->stats.payload_bytes += payload;
        ++cache->stats.entries;
        return;
    }
}
