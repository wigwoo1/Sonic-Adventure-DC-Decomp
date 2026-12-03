/* Authored SDK atan2 error wrapper around the existing qualified value service.
 * Reuses the real Frame pad_atan2 and camera_math errno owners. */
#include <stdint.h>
#include "jp_ninja_camera_math.h"
extern float jp_pad_atan2(float y, float x);

__declspec(dllexport) float jp_camera_atan2(float y, float x)
{
    union { float value; uint32_t word; } result;
    result.value = jp_pad_atan2(y, x);
    if ((result.word & 0x7f800000u) == 0x7f800000u)
        jp_sdk_math_errno = (result.word & 0x007fffffu) ? 1101 : 1100;
    return result.value;
}
