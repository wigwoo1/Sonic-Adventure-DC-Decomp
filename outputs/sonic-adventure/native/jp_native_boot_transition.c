/* Build with the private main.h import view for the shared game-mode owner. */
#include "main.h"

__declspec(dllimport) int jp_boot_new_game_checked(void);
__declspec(dllimport) void boot_init(void);
__declspec(dllimport) void boot_finish(void);

__declspec(dllexport) int jp_boot_to_logo(void)
{
    if (game_mode != GAME_MODE_BOOT)
        return -1;
    const int status = jp_boot_new_game_checked();
    if (status)
        return status;
    boot_init();
    game_mode = GAME_MODE_LOGO;
    boot_finish();
    return 0;
}
