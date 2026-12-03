/* Private integration fixture. All script, queue, draw and destruction bodies
 * are the actual pinned original routines, with the native ownership boundary. */
#include <string.h>
#undef NULL
#include "event/event.h"
#include "event/play.h"
#include "collision/collision.h"
#include "system/frame.h"
#include "jp_native_event_assets.h"
#include "jp_native_character_textures.h"
#include "jp_native_character_switch.h"
#include "jp_native_textures.h"
#define JP_MOTION_API __declspec(dllimport)
#include "jp_native_motion_store.h"
#ifndef NULL
#define NULL ((void *)0)
#endif
static struct task capacity_tasks[JP_EVENT_ASSET_ACTORS+1];
static struct task_work capacity_work[JP_EVENT_ASSET_ACTORS+1];
static struct event_work capacity_events[JP_EVENT_ASSET_ACTORS+1];
static int event_asset_checks;
__declspec(dllexport) int jp_test_event_asset_checks(void){return event_asset_checks;}
static struct jp_event_asset_info asset_info(void)
{struct jp_event_asset_info v={0};jp_event_assets_snapshot(&v);return v;}
__declspec(dllexport) int jp_test_event_asset_lifetimes(NJS_ACTION *action,NJS_TEXLIST *list)
{
    struct task *a=NULL,*b=NULL,*dead=NULL;int result=0,saved_phase=frame_step;
    NJS_MATRIX matrix;njGetMatrix(&matrix);NJS_TEXLIST *saved_list=_nj_current_texlist;
    struct jp_motion_info before={0},now={0};struct jp_character_texture_info textures={0},t={0};
    struct jp_event_asset_info info={0};int free_before=0,largest_before=0,free_after=0,largest_after=0;
    void *drain[512]={0};unsigned drained=0;event_asset_checks=0;
#define EACHECK(x) do{if(!(x)){result=__LINE__;goto done;}event_asset_checks++;}while(0)
    EACHECK(action&&action->object&&action->motion&&list);
    EACHECK(jp_event_assets_snapshot(&info)==0&&!info.actors&&!info.banks&&!info.textures&&!info.orphans&&!info.status);
    EACHECK(jp_motions_snapshot(&before)==0&&jp_character_textures_snapshot(&textures)==0&&textures.users[0]>0);
    event_place_actor(&a,1,2,3,10,20,30);EACHECK(a&&a->work&&a->work->pos.x==1&&a->work->pos.y==2&&a->work->pos.z==3&&a->work->ang.y==20);
    event_set_ang(a,100,200,300);EACHECK(a->work->ang.x==100&&a->work->ang.y==0x4000-200&&a->work->ang.z==300);
    event_set_flags(a,0);event_set_offset(a,4,5,6);event_set_shadow(a,7);event_set_radius(a,8);
    EACHECK(!a->work->event->flags&&a->work->event->offset.x==4&&a->work->collision->shapes->center.z==6&&a->work->event->shadow==7&&a->work->collision->shapes->radius==8);
    event_set_shadow(a,0);event_set_radius(a,0);
    NJS_ACTION local=*action;event_play_action(a,&local,list,1,0,0);local.object=NULL;local.motion=NULL;
    EACHECK(a->work->event->motions&&a->work->event->motions->action.object==action->object&&a->work->event->motions->action.motion==action->motion);
    info=asset_info();EACHECK(!info.status&&info.actors==1&&info.banks==2&&info.textures==1);
    EACHECK(jp_motions_snapshot(&now)==0&&now.live_leases==before.live_leases+2&&jp_character_textures_snapshot(&t)==0&&t.users[0]==textures.users[0]+1);
    event_play_motion(a,action->object,action->motion,list,1,0,2);
    EACHECK(a->work->event->motions->next&&a->work->event->motions->next->blend==2&&asset_info().actors==1);
    event_place_task(&b,event_actor_create,9,8,7,6,5,4);event_set_flags(b,0);event_play_action(b,action,list,1,EVENT_REPEAT,0);
    EACHECK(b&&b->work->pos.x==9&&b->work->ang.y==5&&asset_info().actors==2&&asset_info().banks==2&&asset_info().textures==1);
    EACHECK(jp_motions_snapshot(&now)==0&&now.live_leases==before.live_leases+2&&jp_character_textures_snapshot(&t)==0&&t.users[0]==textures.users[0]+1);
    dead=b;event_kill_task(&b);
    EACHECK(!b&&dead->step==task_destroy&&asset_info().actors==2);
    dead->step(dead);dead=NULL;EACHECK(asset_info().actors==1&&asset_info().banks==2&&asset_info().textures==1);
    frame_step=1;a->work->event->motion_frame=action->motion->nbFrame-2;a->step(a);
    EACHECK(a->work->event->previous&&a->work->event->motions&&!a->work->event->motion_frame&&asset_info().actors==1);
    a->step(a);EACHECK(a->work->event->previous&&a->work->event->motion_frame==1&&asset_info().banks==2);
    a->step(a);EACHECK(!a->work->event->previous&&!a->work->event->motion_frame&&asset_info().banks==2);
    EACHECK(jp_motions_select(5)==JP_MOTION_BUSY&&jp_character_switch(5)==JP_SWITCH_BUSY);
    EACHECK(jp_character_textures_release(0)==JP_CHARACTER_TEXTURE_BUSY&&jp_character_textures_snapshot(&t)==0&&t.users[0]==textures.users[0]+1);
    event_clear_motions(a);EACHECK(!a->work->event->motions&&!a->work->event->previous&&!asset_info().actors&&!asset_info().banks&&!asset_info().textures);
    EACHECK(jp_motions_snapshot(&now)==0&&now.live_leases==before.live_leases&&jp_character_textures_snapshot(&t)==0&&t.users[0]==textures.users[0]);
    /* A motion that ended with no next entry still owns its previous source. */
    event_play_action(a,action,list,1,0,0);a->work->event->motion_frame=action->motion->nbFrame-2;a->step(a);
    EACHECK(!a->work->event->motions&&a->work->event->previous&&asset_info().banks==2&&jp_motions_select(5)==JP_MOTION_BUSY);
    event_clear_motions(a);EACHECK(!asset_info().banks&&!asset_info().textures);
    heap_stats(&free_before,&largest_before);
    event_play_action(a,action,(NJS_TEXLIST *)(uintptr_t)1,1,0,0);
    EACHECK(asset_info().status==JP_EVENT_ASSET_TEXTURE&&!a->work->event->motions&&!asset_info().actors);
    EACHECK(jp_event_assets_clear_error()==0);
    event_play_motion(a,action->object,(NJS_MOTION *)(uintptr_t)1,list,1,0,0);
    EACHECK(asset_info().status==JP_EVENT_ASSET_MOTION&&!a->work->event->motions&&jp_motions_snapshot(&now)==0&&now.live_leases==before.live_leases);
    EACHECK(jp_event_assets_clear_error()==0);
    heap_stats(&free_after,&largest_after);EACHECK(free_before==free_after&&largest_before==largest_after);
    /* Consume actual free blocks, including their headers, then prove safe OOM. */
    for(;;){
        int largest=0;heap_stats(NULL,&largest);if(largest<=(int)(4*sizeof(void *)))break;
        EACHECK(drained<512);drain[drained]=heap_alloc(largest-(int)(4*sizeof(void *)));EACHECK(drain[drained]!=NULL);drained++;
    }
    event_play_action(a,action,list,1,0,0);
    EACHECK(asset_info().status==JP_EVENT_ASSET_LIMIT&&!a->work->event->motions&&!asset_info().actors);
    while(drained)heap_free(drain[--drained]);EACHECK(jp_event_assets_clear_error()==0);
    heap_stats(&free_after,&largest_after);EACHECK(free_before==free_after&&largest_before==largest_after);
    /* A real provider error leaves a protected orphan instead of losing it. */
    event_play_action(a,action,list,1,0,0);EACHECK(!asset_info().status&&asset_info().actors==1);
    EACHECK(jp_texture_resolve(UINT32_MAX)==NULL&&jp_textures_status()!=0);event_clear_motions(a);
    info=asset_info();EACHECK(info.status==JP_EVENT_ASSET_CLEANUP&&!info.actors&&!info.banks&&info.textures==1&&info.orphans==1);
    EACHECK(jp_character_textures_release(0)==JP_CHARACTER_TEXTURE_BUSY);
    jp_textures_clear_error();EACHECK(jp_event_assets_collect()==0&&jp_event_assets_clear_error()==0&&!asset_info().orphans&&!asset_info().textures);
    /* A bounded work table uses shared bank/list references, not one lease
     * per actor. Synthetic work records avoid consuming the real task pool. */
    memset(capacity_tasks,0,sizeof capacity_tasks);memset(capacity_work,0,sizeof capacity_work);memset(capacity_events,0,sizeof capacity_events);
    for(unsigned i=0;i<JP_EVENT_ASSET_ACTORS+1;i++){capacity_tasks[i].work=&capacity_work[i];capacity_work[i].event=&capacity_events[i];}
    for(unsigned i=0;i<JP_EVENT_ASSET_ACTORS;i++)event_play_motion(&capacity_tasks[i],action->object,action->motion,list,1,0,0);
    info=asset_info();EACHECK(!info.status&&info.actors==JP_EVENT_ASSET_ACTORS&&info.banks==2&&info.textures==1);
    EACHECK(jp_motions_snapshot(&now)==0&&now.live_leases==before.live_leases+2&&jp_character_textures_snapshot(&t)==0&&t.users[0]==textures.users[0]+1);
    event_play_action(&capacity_tasks[JP_EVENT_ASSET_ACTORS],action,list,1,0,0);
    EACHECK(asset_info().status==JP_EVENT_ASSET_LIMIT&&!capacity_events[JP_EVENT_ASSET_ACTORS].motions&&asset_info().actors==JP_EVENT_ASSET_ACTORS);
    for(unsigned i=0;i<JP_EVENT_ASSET_ACTORS;i++)event_clear_motions(&capacity_tasks[i]);
    EACHECK(jp_event_assets_clear_error()==0&&!asset_info().actors&&!asset_info().banks&&!asset_info().textures);
    heap_stats(&free_after,&largest_after);EACHECK(free_before==free_after&&largest_before==largest_after);
    /* Original event_free -> clear is used by actual deferred destruction. */
    event_play_action(a,action,list,1,EVENT_REPEAT,0);dead=a;event_kill_task(&a);
    EACHECK(!a&&asset_info().actors==1&&dead->step==task_destroy);dead->step(dead);dead=NULL;
    EACHECK(!asset_info().actors&&!asset_info().banks&&!asset_info().textures&&!asset_info().orphans);
    EACHECK(jp_motions_snapshot(&now)==0&&now.live_leases==before.live_leases&&jp_character_textures_snapshot(&t)==0&&t.users[0]==textures.users[0]);
    event_play_action(NULL,(NJS_ACTION *)(uintptr_t)1,(NJS_TEXLIST *)(uintptr_t)1,1,0,0);event_play_motion(NULL,NULL,NULL,NULL,1,0,0);event_clear_motions(NULL);
    event_set_ang(NULL,1,2,3);event_set_offset(NULL,1,2,3);event_set_flags(NULL,0);event_set_shadow(NULL,1);event_set_radius(NULL,1);
    EACHECK(!asset_info().status&&!asset_info().actors);
done:
    while(drained)heap_free(drain[--drained]);jp_textures_clear_error();
    for(unsigned i=0;i<JP_EVENT_ASSET_ACTORS+1;i++)if(capacity_events[i].motions||capacity_events[i].previous)event_clear_motions(&capacity_tasks[i]);
    if(dead)task_destroy(dead);if(a)task_destroy(a);if(b)task_destroy(b);
    jp_event_assets_collect();jp_event_assets_clear_error();frame_step=saved_phase;njSetMatrix(NULL,&matrix);_nj_current_texlist=saved_list;
#undef EACHECK
    return result;
}
