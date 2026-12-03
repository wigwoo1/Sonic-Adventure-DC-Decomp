/* Replaces the earlier actor capture boundary; the queue/frame owners stay
 * single. The queue's discard calls enter this hook only AFTER successful
 * full reset/init/shutdown. Aborting one active batch does not enter it. */
#include "jp_native_actor_render.h"
#include "jp_native_event_assets.h"
#include "jp_native_event_capture.h"
#include "jp_native_frames_internal.h"
int jp_actor_unchecked_frames_submit(uint64_t *);
static uint64_t actor_rejections;
static struct jp_event_capture_info info;
__declspec(dllexport) uint64_t jp_actor_capture_rejections(void){return actor_rejections;}
int jp_event_capture_snapshot(struct jp_event_capture_info *out)
{
    struct jp_event_asset_info assets;int rc=jp_event_assets_snapshot(&assets);
    if(rc)return rc;if(!out)return JP_EVENT_ASSET_ARGUMENT;*out=info;return 0;
}
void jp_event_capture_record_discard(void)
{
    jp_frames_record_discard();++info.resets;
    struct jp_event_asset_info assets;
    if(jp_event_assets_snapshot(&assets)){info.tainted=1;return;}
    info.failure_checkpoint=assets.failed;info.tainted=0;
}
int jp_frames_submit(uint64_t *out)
{
    struct jp_actor_render_info actor;
    if(jp_actor_render_snapshot(&actor)||actor.status||actor.scopes){
        ++actor_rejections;return jp_frames_report_error(JP_FRAME_STATE);
    }
    struct jp_event_asset_info assets;
    if(jp_event_assets_snapshot(&assets)||assets.status||assets.orphans||
       assets.failed!=info.failure_checkpoint||info.tainted){
        ++info.rejections;info.tainted=1;return jp_frames_report_error(JP_FRAME_STATE);
    }
    return jp_actor_unchecked_frames_submit(out);
}
