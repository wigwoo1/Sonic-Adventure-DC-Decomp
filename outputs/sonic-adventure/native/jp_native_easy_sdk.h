#ifndef JP_NATIVE_EASY_SDK_H
#define JP_NATIVE_EASY_SDK_H
#include "jp_native_easy_model.h"
struct jp_easy_model_span {
    NJS_MODEL *model;
    size_t points,normals,materials;
    const struct jp_easy_mesh_span *spans;
    size_t meshsets;
};
/* Borrowed entries must be sorted by native model address and remain live
 * through the synchronous scope. SDK draws reject unregistered pointers.
 * Geometry is copied into the existing retained frame; texture lifetimes are
 * held by its owner. Light settings retain the original SDK global lifetime. */
__declspec(dllexport) int jp_easy_model_scope_begin(const struct jp_easy_model_span *,size_t,size_t);
__declspec(dllexport) int jp_easy_model_scope_status(void);
__declspec(dllexport) int jp_easy_model_scope_end(void);
__declspec(dllexport) void jp_easy_light_snapshot(struct jp_easy_calc_work *);
__declspec(dllexport) void jp_easy_light_restore(const struct jp_easy_calc_work *);
#endif
