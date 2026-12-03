/* Native SDK vector length: njScalor's SH-4 FIPR followed by FSQRT. */
#include <mathf.h>
#include <ninja.h>
Float njScalor(NJS_VECTOR *v) {
    return sqrtf((v->x*v->x+v->y*v->y)+v->z*v->z);
}
