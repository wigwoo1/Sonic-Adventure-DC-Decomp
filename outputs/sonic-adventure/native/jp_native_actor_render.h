#ifndef JP_NATIVE_ACTOR_RENDER_H
#define JP_NATIVE_ACTOR_RENDER_H
#include <stddef.h>
#include <stdint.h>
struct jp_actor_render_info {
    uint64_t calls,raw_calls,skipped,rejected,catalog_rebuilds;
    uint32_t status,regions,scopes,reserved;
};
/* One game thread. Normal event_actor_step enters/leaves automatically. Extra
 * synchronous actor producers may use these scopes explicitly. Model pointers
 * must belong to the live compiled model owner; dynamic/morphed/stage-owned
 * regions need an additional owner integration before they can be accepted.
 * Errors latch until clear: 100 catalog format/capacity, 103 unknown span,
 * 104 owner/scope state, 200+render, 300+queue, 400+frame provider error.
 * A failure may follow earlier valid packets. The frame owner must check the
 * status and retire/discard that recording. Clear does not discard packets. */
__declspec(dllexport) int jp_actor_render_scope_begin(void);
__declspec(dllexport) int jp_actor_render_scope_end(void);
__declspec(dllexport) int jp_actor_render_status(void);
__declspec(dllexport) void jp_actor_render_clear_error(void);
__declspec(dllexport) int jp_actor_render_snapshot(struct jp_actor_render_info *);
#endif
