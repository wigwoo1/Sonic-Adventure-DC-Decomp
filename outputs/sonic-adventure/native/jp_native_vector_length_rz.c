/* Pinned SDK length operation: FIPR of (x,y,z,0), followed by FSQRT.
 * Both operations reuse the existing RZ/DN1 value services. */
#include <ninja.h>
#include "jp_native_action_numeric.h"
float jp_primitive_sqrt(float);
Float njScalor(NJS_VECTOR *v)
{
    return jp_primitive_sqrt(jp_action_fipr_self(v->x,v->y,v->z,0.0F));
}
