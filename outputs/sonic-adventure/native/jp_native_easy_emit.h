#ifndef JP_NATIVE_EASY_EMIT_H
#define JP_NATIVE_EASY_EMIT_H
#include <stdint.h>
#include <stddef.h>
#include <ninja.h>
struct jp_easy_projected_point { float x,y,reciprocal_z,intensity; };
struct jp_easy_projection { float x,y,center_x,center_y; };
/* Borrowed spans must describe live, nonoverlapping caller storage. Output
 * consists of 32-byte Easy intensity vertex packets, without a list header.
 * The caller reserves transport space and retains any texture separately.
 * Validation errors leave output bytes and the written count unchanged.
 * This entry is synchronous and uses the existing single game-thread owner. */
__declspec(dllexport) int jp_easy_emit_mesh(NJS_MESHSET *,size_t,size_t,
    const struct jp_easy_projected_point *,size_t,int,int,
    const struct jp_easy_projection *,void *,size_t,size_t *);
#endif
