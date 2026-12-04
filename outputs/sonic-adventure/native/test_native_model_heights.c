/* Test-only independent C layout report for native pointer-bearing inputs. */
#include <stddef.h>
#include <stdint.h>
#undef NULL
#include <ninja.h>
#include "collision/polygon.h"
__declspec(dllexport) void jp_test_model_height_layout(uint32_t *out)
{
    out[0]=sizeof(NJS_OBJECT);out[1]=offsetof(NJS_OBJECT,model);
    out[2]=offsetof(NJS_OBJECT,pos);out[3]=offsetof(NJS_OBJECT,ang);
    out[4]=offsetof(NJS_OBJECT,scl);out[5]=sizeof(NJS_MODEL);
    out[6]=offsetof(NJS_MODEL,meshsets);out[7]=offsetof(NJS_MODEL,nbMeshset);
    out[8]=sizeof(NJS_MESHSET);out[9]=offsetof(NJS_MESHSET,meshes);
    out[10]=sizeof(struct height_query);out[11]=sizeof(struct surface);
}
