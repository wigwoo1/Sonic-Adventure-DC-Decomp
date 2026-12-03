/* Included only in the real original camera owner for ABI/state observations. */
__declspec(dllexport) void jp_test_camera_placement_layout(unsigned *out)
{
    out[0] = sizeof(struct task_work);
    out[1] = __builtin_offsetof(struct task_work, ang);
    out[2] = __builtin_offsetof(struct task_work, pos);
    out[3] = __builtin_offsetof(struct task_work, scl);
    out[4] = __builtin_offsetof(struct task_work, collision);
    out[5] = __builtin_offsetof(struct task_work, event);
    out[6] = sizeof camera_state_record;
    out[7] = sizeof camera_control_record;
    out[8] = __builtin_offsetof(struct camera_control, type);
    out[9] = __builtin_offsetof(struct camera_control, adjust);
}

/* Test-only seed/restore of the actual private counter; no production setter. */
__declspec(dllexport) int jp_test_camera_ease_left(int value, int set)
{
    int previous = camera_ease_left;
    if (set) camera_ease_left = value;
    return previous;
}

__declspec(dllexport) uint32_t jp_test_camera_atan2_word(uint32_t y, uint32_t x)
{
    union { float value; uint32_t word; } a,b,result;
    a.word = y; b.word = x;
    result.value = jp_camera_atan2(a.value,b.value);
    return result.word;
}
