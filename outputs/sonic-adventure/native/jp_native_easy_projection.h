#ifndef JP_NATIVE_EASY_PROJECTION_H
#define JP_NATIVE_EASY_PROJECTION_H
#include "jp_native_easy_emit.h"
/* Native layout of njModelE.c's calc_work. Cached/store-queue aliases become
 * the same caller-owned native output span; no MMIO/cache effects are needed. */
struct jp_easy_calc_work {
    NJS_VECTOR light_direction;
    Float negative_diffuse;
    Sint32 point_count;
    struct jp_easy_projected_point *queue_points;
    NJS_POINT3 *points;
    NJS_VECTOR *normals;
    Float ambient;
    Float projection_x,projection_y,center_x,center_y;
    struct jp_easy_projected_point *cache_points;
};
/* Counts describe live caller spans. Input/work/output/result spans must not
 * overlap; points and normals may share read-only storage. On validation failure
 * no caller bytes change. Zero count is a safe native extension of the SDK's
 * positive-count precondition. Projection values preserve original FP results,
 * including infinities/NaNs for singular view depth; drawing validates them. */
__declspec(dllexport) int jp_easy_project(const struct jp_easy_calc_work *,size_t,size_t,size_t,Sint32 *);
#endif
