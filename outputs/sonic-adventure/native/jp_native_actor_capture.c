/* Keep failed or still-running actor scopes out of captured GPU frames. */
#include "jp_native_actor_render.h"
#include "jp_native_frames_internal.h"
int jp_actor_unchecked_frames_submit(uint64_t *);
static uint64_t rejected;
__declspec(dllexport) uint64_t jp_actor_capture_rejections(void){return rejected;}
int jp_frames_submit(uint64_t *out){
    struct jp_actor_render_info actor;
    if(jp_actor_render_snapshot(&actor) || actor.status || actor.scopes){
        ++rejected;return jp_frames_report_error(JP_FRAME_STATE);
    }
    return jp_actor_unchecked_frames_submit(out);
}
