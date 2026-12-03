/* Native SDK boundary for the original three-vector FIPR contract. */
#include <ninja.h>
#include <stdint.h>
#include <string.h>
#include "../third_party/skmp-sh4-fpu/sh4_fpu_approx.h"

Float njInnerProduct(NJS_VECTOR *a,NJS_VECTOR *b)
{
    uint32_t x[4]={0},y[4]={0},word;
    Float result;
    memcpy(x,a,12);memcpy(y,b,12);
    /* Original FIPR FV4,FV0: b is FVm, a is FVn. The truncated multiplier
     * model can distinguish the order even for finite input values. */
    word=sh4_fipr(y,x,1);
    memcpy(&result,&word,4);
    return result;
}

/* Test-only return adapter avoids host-language NaN payload conversion. */
__declspec(dllexport) uint32_t jp_test_inner_product_word(NJS_VECTOR *a,NJS_VECTOR *b)
{
    Float value=njInnerProduct(a,b);uint32_t word;
    memcpy(&word,&value,4);return word;
}
