/* Included after the existing authored camera-math source. Reuse its private
 * asin value chain and sole errno owner; do not duplicate numeric tables. */
__declspec(dllexport) uint32_t jp_rz_camera_asin(uint32_t x)
{
    uint32_t value=asin_value(x);
    if((value&0x7fffffffu)>=0x7f800000u)
        jp_sdk_math_errno=(value&0x7fffffu)?1101:1100;
    return value;
}
__declspec(dllexport) float jp_camera_asin(float x)
{
    union {float value;uint32_t word;} result;
    result.value=x;result.word=jp_rz_camera_asin(result.word);
    return result.value;
}
