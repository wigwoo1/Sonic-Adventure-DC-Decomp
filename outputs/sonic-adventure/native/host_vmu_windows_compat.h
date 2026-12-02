#ifndef HOST_VMU_WINDOWS_COMPAT_H
#define HOST_VMU_WINDOWS_COMPAT_H

/* MinGW supplies ssize_t here. Parse Win32 declarations before removing
 * names that collide with libgimbal property flags and result selectors. */
#include <sys/types.h>
#include <windows.h>
#undef IN
#undef OUT
#undef ERROR

#endif
