/* Value translation of system/math.src's vector_unit and angle_arc_tan2.
 * Fixed single RZ/DN1; uses the existing instruction numerical services.
 * The pinned original lookup table is generated privately by the builder. */
#include <ninja.h>
#include <stdint.h>
#include <string.h>
#include "system/math.h"
#include "jp_native_sprite_numeric.h"
#include "../third_party/skmp-sh4-fpu/sh4_fpu_approx.h"
float jp_sdk_motion_from_int(int32_t);
int32_t jp_sdk_motion_to_int(float);

static const int16_t angles[514] = {
#include "e101_atan_table.inc"
};

Float vector_unit(NJS_VECTOR *vector, NJS_VECTOR *out)
{
    uint32_t v[4] = {0}, reciprocal;
    float scale, result[3];
    memcpy(v, vector, 12);
    reciprocal = sh4_fsrra(sh4_fipr(v, v, 1), 1);
    memcpy(&scale, &reciprocal, 4);
    for (unsigned i = 0; i < 3; ++i) {
        float input;
        memcpy(&input, &v[i], 4);
        result[i] = jp_sprite_multiply(input, scale);
    }
    memcpy(out, result, 12);
    return scale;
}

Angle angle_arc_tan2(Float y, Float x)
{
    uint32_t bits;
    unsigned octant = 0;
    if (jp_sprite_eq(y, 0.0F) && jp_sprite_eq(x, 0.0F))
        return INT32_MIN;
    if (!jp_sprite_gt(x, 0.0F)) {
        memcpy(&bits, &x, 4); bits &= 0x7fffffffu; memcpy(&x, &bits, 4);
        octant = 4;
    }
    if (!jp_sprite_gt(y, 0.0F)) {
        memcpy(&bits, &y, 4); bits &= 0x7fffffffu; memcpy(&y, &bits, 4);
        octant += 2;
    }
    if (!jp_sprite_gt(x, y)) {
        float old = y; y = x; x = old;
        octant += 1;
    }
    float place = jp_sprite_multiply(512.0F, jp_sprite_divide(y, x));
    int32_t index = jp_sdk_motion_to_int(place);
    /* Original nonfinite inputs may index arbitrary memory. Keep this host
     * boundary bounded; only finite-input equivalence is qualified. */
    if ((uint32_t)index > 512u) return INT32_MIN;
    float fraction = jp_sprite_subtract(place, jp_sdk_motion_from_int(index));
    int32_t delta = angles[index+1] - angles[index];
    float interpolated = jp_sprite_multiply(jp_sdk_motion_from_int(delta), fraction);
    int32_t angle = angles[index] + jp_sdk_motion_to_int(jp_sprite_add(interpolated, 0.5F));
    switch (octant) {
    case 0: return angle;
    case 1: return 0x4000 - angle;
    case 2: return -angle;
    case 3: return angle - 0x4000;
    case 4: return 0x8000 - angle;
    case 5: return 0x4000 + angle;
    case 6: return angle - 0x8000;
    default: return -0x4000 - angle;
    }
}

/* Preserve float return bits through Python's ABI for exceptional vectors. */
__declspec(dllexport) uint32_t jp_test_vector_unit_word(NJS_VECTOR *v, NJS_VECTOR *out)
{
    float result = vector_unit(v, out); uint32_t bits;
    memcpy(&bits, &result, 4); return bits;
}
