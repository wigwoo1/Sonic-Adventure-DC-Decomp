#ifndef JP_NATIVE_TRY_PRESENT_H
#define JP_NATIVE_TRY_PRESENT_H

#include "jp_native_window.h"

enum { JP_PRESENT_BUSY = 102, JP_PRESENT_OCCLUDED = 103 };

/* Request an immediate, sync-interval-zero Present. A busy or occluded result
 * leaves the success counter unchanged and permits retrying the staged frame. */
JP_PACKET_API int jp_window_try_present(struct jp_window *, struct jp_gpu_failure *);

#endif
