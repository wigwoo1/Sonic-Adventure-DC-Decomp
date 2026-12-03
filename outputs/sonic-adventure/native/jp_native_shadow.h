#ifndef JP_NATIVE_SHADOW_H
#define JP_NATIVE_SHADOW_H
#include "jp_native_easy_object.h"
#include "system/task.h"
/* Original void game entry with a checked native ownership scope. Status is
 * per call. Zero also covers the original frame_step skip. 100 = bad input,
 * 103 = regular textures unavailable, 106 = matrix capacity/state; other
 * errors are the checked Easy object/model result. Caller retires any earlier
 * frame packets after a transport failure. Single game-thread owner. */
__declspec(dllexport) int jp_shadow_draw_status(void);
#endif
