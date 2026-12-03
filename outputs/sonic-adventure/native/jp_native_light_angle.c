/* Authored typed native contract for the original SDK's assembly setter.
 * NJS_LIGHT has native pointer widths; original SH-4 byte offsets do not. */
#include <ninja.h>
#include <stdint.h>
#include <string.h>
#include "../third_party/skmp-sh4-fpu/sh4_fpu_approx.h"
uint32_t jp_rz_scalar32_multiply(uint32_t,uint32_t);
void njSetLightAngle(NJS_LIGHT *light,Angle inner,Angle outer)
{
    uint32_t sine,cosine,ci,co,packed;
    light->attr.iang=inner;light->attr.oang=outer;
    sh4_fsca((uint32_t)inner,1,&sine,&cosine);ci=jp_rz_scalar32_multiply(cosine,cosine);
    sh4_fsca((uint32_t)outer,1,&sine,&cosine);co=jp_rz_scalar32_multiply(cosine,cosine);
    memcpy(&light->ltcal.cosi,&ci,4);memcpy(&light->ltcal.cose,&co,4);
    packed=((uint32_t)inner<<16)|((uint32_t)outer&65535u);memcpy(&light->ltcal.reserve,&packed,4);
}
