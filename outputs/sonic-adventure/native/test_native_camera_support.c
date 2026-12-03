/* Test-only bit-preserving return adapters. All work runs in real providers. */
#include <stdint.h>
#include <ninja.h>
#include "system/util.h"

union support_word { uint32_t word; float value; };

__declspec(dllexport) uint32_t jp_test_camera_support_float(uint32_t a,
                                                          uint32_t b,
                                                          uint32_t c)
{
    union support_word x, y, z, result;
    x.word = a; y.word = b; z.word = c;
    result.value = float_approach(x.value, y.value, z.value);
    return result.word;
}

__declspec(dllexport) uint32_t jp_test_camera_support_distance(
    int line, NJS_POINT3 *p, void *other, NJS_POINT3 *closest)
{
    union support_word result;
    result.value = line ? njDistanceP2L(p, (NJS_LINE *)other, closest)
                        : njDistanceP2P(p, (NJS_POINT3 *)other);
    return result.word;
}
