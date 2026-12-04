/* Native translation of the pinned SDK's three FSUB instructions.
 * Read all six operands before stores, including partially overlapping input.
 * Arithmetic uses the existing fixed single-precision RZ/DN1 service. */
#include "jp_native_sprite_numeric.h"
__declspec(dllexport) void njSubVector(float *destination, float *source)
{
    float x=jp_sprite_subtract(destination[0],source[0]);
    float y=jp_sprite_subtract(destination[1],source[1]);
    float z=jp_sprite_subtract(destination[2],source[2]);
    destination[2]=z;
    destination[1]=y;
    destination[0]=x;
}
