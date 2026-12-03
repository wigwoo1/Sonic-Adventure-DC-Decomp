#ifndef JP_NATIVE_EASY_MODEL_H
#define JP_NATIVE_EASY_MODEL_H
#include "jp_native_easy_projection.h"
struct jp_easy_mesh_span {size_t indices,uvs;};
/* Caller supplies actual live model/array extents. Workspace is temporary,
 * bounded by budget. Projection output is -1 when model clipping rejects it.
 * Invalid inputs fail before packet submission; a transport failure after a
 * completed batch can leave that batch recorded for the caller to reset. */
__declspec(dllexport) int jp_easy_draw_model_bounded(NJS_MODEL *,size_t,size_t,size_t,
    const struct jp_easy_mesh_span *,size_t,const struct jp_easy_calc_work *,size_t,Sint32 *);
#endif
