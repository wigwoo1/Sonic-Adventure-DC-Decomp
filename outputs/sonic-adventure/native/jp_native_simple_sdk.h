#ifndef JP_NATIVE_SIMPLE_SDK_H
#define JP_NATIVE_SIMPLE_SDK_H

#include "jp_native_simple_calc.h"

struct simple_mesh_span { size_t indices, uvs; };
struct simple_model_span {
    NJS_MODEL *model;
    size_t points, normals, materials;
    const struct simple_mesh_span *spans;
    size_t meshsets;
};

enum jp_simple_asset_kind {
    JP_SIMPLE_ASSET_DATA,
    JP_SIMPLE_ASSET_MODEL,
    JP_SIMPLE_ASSET_MESHSET
};

/* Regions are borrowed from a live asset owner, sorted by increasing base
 * address and nonoverlapping. Use element size one for packed flat arrays.
 * Pointer-bearing objects must declare their kind and native element size.
 * Scratch storage is caller-owned and reused between synchronous draws. */
struct jp_simple_asset_region {
    const void *base;
    size_t bytes;
    size_t element;
    enum jp_simple_asset_kind kind;
};

/* ABI of the model owner's indexed entry export. The reader returns zero
 * on success. Only array, model and meshset records become draw regions. */
struct jp_simple_owner_record {
    const char *name;
    void *data;
    size_t host_bytes;
    uint32_t address, original_bytes, kind, original_element, host_element;
};
typedef int (*jp_simple_owner_reader)(unsigned,struct jp_simple_owner_record *);
typedef int (*jp_simple_catalog_draw)(void *);

/* Build a reusable catalog without opening a draw scope. The workspace may
 * be overwritten on failure, but the written count changes only on success.
 * Keep the asset owner live while using any of the resulting regions. */
__declspec(dllexport) int jp_simple_model_catalog_read(jp_simple_owner_reader,unsigned,
                                                       struct jp_simple_asset_region *,size_t,size_t *);
__declspec(dllexport) int jp_simple_model_scope_begin(const struct simple_model_span *,size_t);
__declspec(dllexport) int jp_simple_model_scope_begin_catalog(const struct jp_simple_asset_region *,size_t,
                                                               struct simple_mesh_span *,size_t);
__declspec(dllexport) int jp_simple_model_scope_end(void);
__declspec(dllexport) int jp_simple_model_scope_status(void);

/* Capture a synchronous producer into its own retained frame. Requires an
 * empty command queue and a live asset owner. Once drawing begins, any
 * prepared texture references belong to this recording. The callback leaves
 * scope and frame ownership to this entry. Failure leaves the output ID
 * unchanged. A rollback failure returns 105 and leaves diagnostics set. */
__declspec(dllexport) int jp_simple_model_catalog_capture(const struct jp_simple_asset_region *,size_t,
    struct simple_mesh_span *,size_t,jp_simple_catalog_draw,void *,uint64_t *);

#endif
