#ifndef JP_NATIVE_VMU_HANDOFF_H
#define JP_NATIVE_VMU_HANDOFF_H

#include "jp_native_vmu_store.h"

enum jp_vmu_handoff_phase {
    JP_HANDOFF_IDLE,
    JP_HANDOFF_WINDOW,
    JP_HANDOFF_RECLAIM,
    JP_HANDOFF_MOUNT,
    JP_HANDOFF_READY,
    JP_HANDOFF_MOUNT_FAILED,
    JP_HANDOFF_EXPORTING,
    JP_HANDOFF_EXPORT_FAILED,
    JP_HANDOFF_READING,
    JP_HANDOFF_READ_READY,
    JP_HANDOFF_READ_FAILED
};

enum {
    JP_HANDOFF_WRITE = 1,
    JP_HANDOFF_AUDIO = 2,
    JP_HANDOFF_HIDDEN = 4,
    JP_HANDOFF_WIDGET = 8
};

struct jp_vmu_handoff_info {
    uint32_t phase, pid, launch_error, child_exit, storage_status;
    int32_t filesystem_status;
};

/* Initializes the VMU storage directory for SDK drive A1. Initialize the SDK
 * and attach drive 0 normally afterward. All calls stay on the owner thread. */
JP_VMU_API int jp_vmu_handoff_initialize(const wchar_t *directory);

/* Start after a successful SDK export completion and outside its callback.
 * Authorize only the child mode selected by flags. Poll must continue until
 * ready or mount-failed, including after launch errors. The child is never
 * terminated by this adapter. Check launch_error and child_exit separately. */
JP_VMU_API int jp_vmu_handoff_start(const wchar_t *window_exe, uint32_t flags);
JP_VMU_API int jp_vmu_handoff_poll(struct jp_vmu_handoff_info *out);

/* Ask the active VMU window to close normally and return drive 0. The
 * window keeps committed checkpoints and discards unsaved changes. Poll
 * until ready or mount-failed, even if the window is still starting.
 * Repeated requests for the same active window are safe. */
JP_VMU_API int jp_vmu_handoff_request_return(void);

/* Use after SDK shutdown, and only when no handoff is in flight. */
JP_VMU_API int jp_vmu_handoff_shutdown(void);

#endif
