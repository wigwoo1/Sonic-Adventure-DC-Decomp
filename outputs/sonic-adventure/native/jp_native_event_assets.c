#include <stddef.h>
#include <string.h>
#undef NULL
#include "event/event.h"
#include "event/play.h"
#include "jp_native_event_assets.h"
#define JP_MOTION_API __declspec(dllimport)
#include "jp_native_motion_store.h"
#include "jp_native_character_textures.h"

struct actor_assets {struct task_work *work;uint32_t banks,textures;};
static struct {
    struct jp_event_asset_info info;
    struct actor_assets actors[JP_EVENT_ASSET_ACTORS];
    struct {uint64_t token;uint32_t users;} banks[JP_MOTION_BANK_COUNT];
    struct {uint32_t owned,users;} textures[8];
    uint32_t releasing; /* character + 1 only while retiring our own reference */
    struct event_motion *reserved;
} assets;
void jp_original_event_play_action(struct task *,NJS_ACTION *,NJS_TEXLIST *,Float,int,int);
void jp_original_event_play_motion(struct task *,NJS_OBJECT *,NJS_MOTION *,NJS_TEXLIST *,Float,int,int);
void jp_original_event_motions_clear(struct task_work *);

static int fail(int code,int native)
{
    if(!assets.info.status){assets.info.status=(uint32_t)code;assets.info.native_error=(uint32_t)native;}
    assets.info.failed++;return code;
}
static int owner(struct jp_motion_info *m,struct jp_character_texture_info *t)
{
    int rc=jp_motions_snapshot(m);if(rc)return rc==JP_MOTION_THREAD?JP_EVENT_ASSET_THREAD:JP_EVENT_ASSET_STATE;
    rc=jp_character_textures_snapshot(t);return rc==JP_CHARACTER_TEXTURE_THREAD?JP_EVENT_ASSET_THREAD:rc?JP_EVENT_ASSET_STATE:0;
}
uint32_t jp_event_assets_texture_floor(uint32_t character)
{return character<8&&assets.releasing!=character+1?assets.textures[character].owned:0;}
int jp_event_assets_snapshot(struct jp_event_asset_info *out)
{
    struct jp_motion_info m;struct jp_character_texture_info t;int rc=owner(&m,&t);if(rc)return rc;
    if(!out)return JP_EVENT_ASSET_ARGUMENT;
    struct jp_event_asset_info v=assets.info;v.actors=v.banks=v.textures=v.orphans=0;
    for(unsigned i=0;i<JP_EVENT_ASSET_ACTORS;i++)v.actors+=assets.actors[i].work!=NULL;
    for(unsigned i=0;i<8;i++){
        v.banks+=assets.banks[i].token!=0;v.textures+=assets.textures[i].owned!=0;
        v.orphans+=(assets.banks[i].token&&!assets.banks[i].users)+(assets.textures[i].owned&&!assets.textures[i].users);
    }
    *out=v;return 0;
}
int jp_event_assets_clear_error(void)
{
    struct jp_motion_info m;struct jp_character_texture_info t;int rc=owner(&m,&t);if(rc)return rc;
    assets.info.status=assets.info.native_error=0;return 0;
}
int jp_event_assets_collect(void)
{
    struct jp_motion_info m;struct jp_character_texture_info t;int rc=owner(&m,&t);if(rc)return rc;
    int failed=0;
    for(unsigned i=0;i<8;i++){
        if(assets.banks[i].token&&!assets.banks[i].users){
            rc=jp_motions_release(assets.banks[i].token);
            if(rc){fail(JP_EVENT_ASSET_CLEANUP,rc);failed=1;}else assets.banks[i].token=0;
        }
        if(assets.textures[i].owned&&!assets.textures[i].users){
            assets.releasing=i+1;rc=jp_character_textures_release(i);assets.releasing=0;
            if(rc){fail(JP_EVENT_ASSET_CLEANUP,rc);failed=1;}else assets.textures[i].owned=0;
        }
    }
    return failed?JP_EVENT_ASSET_CLEANUP:0;
}
static struct actor_assets *find(struct task_work *work)
{
    if(!work)return NULL;
    for(unsigned i=0;i<JP_EVENT_ASSET_ACTORS;i++)if(assets.actors[i].work==work)return &assets.actors[i];
    return NULL;
}
/* The original queue still fills/links its own entry. Script calls reserve
 * that one real heap allocation first so exhaustion cannot null-dereference
 * inside the unchecked original body. Other low-level callers are unchanged. */
void *jp_event_assets_queue_calloc(int count,int bytes)
{
    if(assets.reserved&&count==1&&bytes==(int)sizeof(struct event_motion)){
        void *p=assets.reserved;assets.reserved=NULL;return p;
    }
    return heap_calloc(count,bytes);
}
static int retain(struct task_work *work,NJS_OBJECT *object,NJS_MOTION *motion,NJS_TEXLIST *list)
{
    struct jp_motion_info m;struct jp_character_texture_info t;int rc=owner(&m,&t);if(rc)return rc;
    if(assets.info.status)return (int)assets.info.status;
    if(m.phase!=1||t.phase!=1)return fail(JP_EVENT_ASSET_STATE,0);
    if(!work||!work->event||!object||!motion)return fail(JP_EVENT_ASSET_ARGUMENT,0);
    struct actor_assets *a=find(work);
    if(!a)for(unsigned i=0;i<JP_EVENT_ASSET_ACTORS;i++)if(!assets.actors[i].work){a=&assets.actors[i];break;}
    if(!a)return fail(JP_EVENT_ASSET_LIMIT,0);
    /* Locate known texture-list addresses without reading an unknown list. */
    unsigned character=8;
    if(list){
        for(unsigned c=0;c<8&&character==8;c++)if(t.users[c]>0){
            for(unsigned i=0;i<5;i++){
                NJS_TEXLIST *candidate=NULL;rc=jp_character_textures_list(c,i,&candidate);
                if(rc==JP_CHARACTER_TEXTURE_ARGUMENT)break;
                if(rc)return fail(JP_EVENT_ASSET_TEXTURE,rc);
                if(candidate==list){character=c;break;}
            }
        }
        if(character==8)return fail(JP_EVENT_ASSET_TEXTURE,JP_CHARACTER_TEXTURE_ARGUMENT);
    }
    struct jp_motion_view views[2]={{0},{0}};
    rc=jp_motions_acquire_span(object,sizeof *object,JP_MOTION_OBJECT,&views[0]);
    if(rc)return fail(JP_EVENT_ASSET_MOTION,rc);
    rc=jp_motions_acquire_span(motion,sizeof *motion,JP_MOTION_MOTION,&views[1]);
    if(rc){jp_motions_release(views[0].token);return fail(JP_EVENT_ASSET_MOTION,rc);}
    if(character<8&&!assets.textures[character].owned){
        rc=jp_character_textures_acquire(character);
        if(rc){jp_motions_release(views[1].token);jp_motions_release(views[0].token);return fail(JP_EVENT_ASSET_TEXTURE,rc);}
        assets.textures[character].owned=1;
    }
    uint32_t mask=0;
    for(unsigned i=0;i<2;i++){
        unsigned bank=views[i].bank;mask|=1u<<bank;
        if(assets.banks[bank].token)jp_motions_release(views[i].token);
        else assets.banks[bank].token=views[i].token;
    }
    for(unsigned i=0;i<8;i++)if((mask&(1u<<i))&&!(a->banks&(1u<<i)))assets.banks[i].users++;
    if(character<8&&!(a->textures&(1u<<character))){assets.textures[character].users++;a->textures|=1u<<character;}
    a->work=work;a->banks|=mask;assets.info.enqueues++;return 0;
}
void event_play_action(struct task *task,NJS_ACTION *action,NJS_TEXLIST *list,Float speed,int flags,int blend)
{
    if(!task)return;
    /* Original scripts may supply a local descriptor; it is copied by value
     * by the original queue. Only its underlying sources must outlive it. */
    struct jp_motion_info m;struct jp_character_texture_info t;int rc=owner(&m,&t);if(rc)return;
    if(assets.info.status)return;
    if(!action){fail(JP_EVENT_ASSET_ARGUMENT,0);return;}
    struct event_motion *entry=heap_calloc(1,sizeof *entry);
    if(!entry){fail(JP_EVENT_ASSET_LIMIT,0);return;}
    if(retain(task->work,action->object,action->motion,list)){heap_free(entry);return;}
    assets.reserved=entry;jp_original_event_play_action(task,action,list,speed,flags,blend);
}
void event_play_motion(struct task *task,NJS_OBJECT *object,NJS_MOTION *motion,NJS_TEXLIST *list,Float speed,int flags,int blend)
{
    if(!task)return;
    struct jp_motion_info m;struct jp_character_texture_info t;if(owner(&m,&t)||assets.info.status)return;
    struct event_motion *entry=heap_calloc(1,sizeof *entry);
    if(!entry){fail(JP_EVENT_ASSET_LIMIT,0);return;}
    if(retain(task->work,object,motion,list)){heap_free(entry);return;}
    assets.reserved=entry;jp_original_event_play_motion(task,object,motion,list,speed,flags,blend);
}
void event_motions_clear(struct task_work *work)
{
    struct jp_motion_info m;struct jp_character_texture_info t;if(owner(&m,&t))return;
    struct actor_assets *a=find(work);
    jp_original_event_motions_clear(work);
    if(a){
        for(unsigned i=0;i<8;i++){
            if(a->banks&(1u<<i))assets.banks[i].users--;
            if(a->textures&(1u<<i))assets.textures[i].users--;
        }
        memset(a,0,sizeof *a);assets.info.clears++;jp_event_assets_collect();
    }
}
