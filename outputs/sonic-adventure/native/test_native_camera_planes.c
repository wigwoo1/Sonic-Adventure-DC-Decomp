/* Test-only return-word ABI. Preserve SH-4 NaN encodings across Python's
 * host double conversion; production callers use the original functions. */
#include <stdint.h>
#include <string.h>
#include <ninja.h>
__declspec(dllexport) uint32_t jp_test_camera_plane_word(unsigned operation,
    void *a,void *b,void *output)
{
    Float result;
    uint32_t word;
    switch(operation){
    case 0:result=njDistanceL2PL(a,b,output);break;
    case 1:result=njDistanceP2PL(a,b,output);break;
    case 2:result=njDistancePL2PL(a,b,output);break;
    default:return 0xdeadbeefu;
    }
    memcpy(&word,&result,4);
    return word;
}
