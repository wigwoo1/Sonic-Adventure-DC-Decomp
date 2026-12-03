#ifndef JP_NATIVE_EVENT_CAPTURE_H
#define JP_NATIVE_EVENT_CAPTURE_H
#include <stdint.h>
struct jp_event_capture_info {
    uint64_t rejections,resets,failure_checkpoint;
    uint32_t tainted,reserved;
};
/* Read on the resource-owner thread. Error clearing does not validate a
 * partially recorded scene. Only a successful full queue reset/init/shutdown
 * retires its recording and establishes a new failure checkpoint. Submitted
 * frames keep their existing ownership and remain readable/releasable. */
__declspec(dllexport) int jp_event_capture_snapshot(struct jp_event_capture_info *);
#endif
