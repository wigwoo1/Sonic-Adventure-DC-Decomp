/* Authored SDK atan2 error wrapper around the existing qualified value service.
 * Reuses the real Frame pad_atan2 and camera_math errno owners. */
#include <stdint.h>
#include "jp_ninja_camera_math.h"
#include "jp_ninja_fmac_rz.h"
extern float jp_pad_atan2(float y, float x);

__declspec(dllexport) float jp_camera_atan2(float y, float x)
{
    union { float value; uint32_t word; } result;
    result.value = jp_pad_atan2(y, x);
    if ((result.word & 0x7f800000u) == 0x7f800000u)
        jp_sdk_math_errno = (result.word & 0x007fffffu) ? 1101 : 1100;
    return result.value;
}

/* Float-shaped boundary for the exact fused operations in camera helpers. */
__declspec(dllexport) float jp_camera_fmac(float a, float b, float c)
{
    union { float value; uint32_t word; } x,y,z,result;
    x.value=a; y.value=b; z.value=c;
    result.word=jp_rz_scalar32_fmac(x.word,y.word,z.word);
    return result.value;
}
