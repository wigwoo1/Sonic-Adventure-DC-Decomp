/* Legacy dispatcher has no error return. Checked callers retain recovery;
 * legacy callers must stop if the original character change is incomplete. */
#include <windows.h>
#include "jp_native_character_switch.h"
__declspec(dllexport) void set_character(int16_t character)
{
    if (jp_character_switch(character)) ExitProcess(78);
}
int jp_boot_new_game_checked(void);
__declspec(dllexport) void boot_new_game(void)
{
    if (jp_boot_new_game_checked()) ExitProcess(79);
}
