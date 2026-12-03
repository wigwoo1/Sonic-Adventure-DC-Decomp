/* Original dispatcher boundary: task/draw consumers must already be retired.
 * Use the existing character owner, including its game-owned reference, rather
 * than leaving stale switch bookkeeping after the original bulk release. */
#include <windows.h>
#undef TRUE
#undef FALSE
#include "jp_native_character_switch.h"
#include "jp_native_character_textures.h"

__declspec(dllexport) void texture_release_characters(void)
{
    if (jp_character_switch_retire() || jp_character_textures_release_all())
        ExitProcess(77);
}
