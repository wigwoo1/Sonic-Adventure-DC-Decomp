/* Private late-producer fault injection through actual script/task owners. */
#include "event/event.h"
#include "event/play.h"
#include "jp_native_event_assets.h"
#include "jp_native_textures.h"
__declspec(dllexport) int jp_test_event_capture_failure(unsigned mode,NJS_ACTION *action,NJS_TEXLIST *list)
{
    if(mode>1||(mode==1&&(!action||!list)))return JP_EVENT_ASSET_ARGUMENT;
    struct task *task=event_actor_create();if(!task)return JP_EVENT_ASSET_LIMIT;
    if(mode==0)event_play_motion(task,(NJS_OBJECT *)(uintptr_t)1,(NJS_MOTION *)(uintptr_t)1,0,1,0,0);
    else{
        event_play_action(task,action,list,1,EVENT_REPEAT,0);
        struct jp_event_asset_info held={0};jp_event_assets_snapshot(&held);
        if(held.status){task_destroy(task);return (int)held.status;}
        jp_texture_resolve(UINT32_MAX);
    }
    task_destroy(task);struct jp_event_asset_info state={0};jp_event_assets_snapshot(&state);return (int)state.status;
}
