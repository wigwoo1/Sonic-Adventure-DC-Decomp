/* Private world-owner integration fixture. Original actor and all callees run
 * directly; no draw/movement/task replacements are installed. */
#include "collision/collision.h"
#include "event/event.h"
#include "system/frame.h"
#include "jp_native_shadow.h"
#include <string.h>
struct actor_world {
    struct world_object objects[WORLD_OBJECTS],added[ADDED],near[NEAR_ADDED];
    struct land_entry land[NEAR_LAND],entry;
    struct land_table *saved_table,table;
    struct collision_mesh *saved_mesh,mesh;
    NJS_MODEL model;NJS_OBJECT object;struct polygon polygon;
    int enabled,na,nl;Sint16 count,ac;
};
static void actor_world_begin(struct actor_world *s,int sloped){
    memset(s,0,sizeof(*s));s->saved_table=world_land;s->saved_mesh=collision_mesh_list;
    s->enabled=world_land_enabled;s->na=world_near_added_count;s->nl=world_near_land_count;s->count=world_count;s->ac=world_added_count;
    memcpy(s->objects,world_objects,sizeof(s->objects));memcpy(s->added,world_added,sizeof(s->added));
    memcpy(s->near,world_near_added,sizeof(s->near));memcpy(s->land,world_near_land,sizeof(s->land));
    world_added_count=world_near_added_count=world_near_land_count=world_count=0;world_land_enabled=TRUE;
    s->object.model=&s->model;s->object.scl[0]=s->object.scl[1]=s->object.scl[2]=1;s->model.r=100;
    s->polygon.vertex[0]=(NJS_POINT3){-20,sloped?-12:3,-20};
    s->polygon.vertex[1]=(NJS_POINT3){0,sloped?8:3,20};s->polygon.vertex[2]=(NJS_POINT3){20,sloped?8:3,-20};
    s->polygon.center=(NJS_POINT3){0,3,0};s->polygon.radius=1000;
    s->mesh.object=&s->object;s->mesh.flags=WORLD_SOLID;s->mesh.polygons=s->mesh.last=&s->polygon;s->mesh.span=40;
    s->entry.object=&s->object;s->entry.flags=WORLD_SOLID;s->entry.radius=100;s->entry.center=(NJS_POINT3){0,3,0};
    s->table.entries=&s->entry;s->table.count=1;world_land=&s->table;collision_mesh_list=&s->mesh;world_collect_all();
}
static void actor_world_end(struct actor_world *s){
    memcpy(world_objects,s->objects,sizeof(s->objects));memcpy(world_added,s->added,sizeof(s->added));
    memcpy(world_near_added,s->near,sizeof(s->near));memcpy(world_near_land,s->land,sizeof(s->land));
    world_land=s->saved_table;collision_mesh_list=s->saved_mesh;world_land_enabled=s->enabled;
    world_near_added_count=s->na;world_near_land_count=s->nl;world_count=s->count;world_added_count=s->ac;
}
static int actor_checks;
__declspec(dllexport) int jp_test_event_actor_checks(void){return actor_checks;}
__declspec(dllexport) int jp_test_event_actor(void){
    struct actor_world state;struct task *task=0;struct task_work *w=0;
    struct event_path_point points[2]={{0},{0}};struct event_path path={2,points};
    NJS_OBJECT object={0};NJS_MOTION motion={0};NJS_ACTION action={&object,&motion};
    NJS_MATRIX before,after;int result=0;actor_checks=0;
#define ACHECK(x) do{if(!(x)){result=__LINE__;goto done;}actor_checks++;}while(0)
    actor_world_begin(&state,0);njGetMatrix(&before);
    ACHECK(!collision_object_count && !collision_player_count);
    task=event_actor_create();ACHECK(task && task->step==event_actor_step && task->work);w=task->work;
    ACHECK(w->event && w->event->flags==(EVENT_GROUND|EVENT_SLOPE));
    ACHECK(w->collision && w->collision->count==1 && w->collision->kind==COLLISION_OBJECT && (w->collision->flags&COLLISION_OWN_SHAPES));
    ACHECK(w->collision->shapes->flags==SHAPE_SPHERE && w->collision->shapes->radius==0);
    w->pos=(NJS_POINT3){0,12,0};event_mouth_start(w,"A");const char *text=w->event->mouth.text;
    task->step(task);ACHECK(w->event->mouth.text!=text && w->pos.y==12 && !collision_object_count);
    event_mouth_stop(w);points[0].pos=(NJS_POINT3){0,10,0};points[1].pos=(NJS_POINT3){2,10,2};
    event_paths_add(w,&path,.25f,EVENT_REPEAT);task->step(task);ACHECK(w->pos.y==3 && !w->pos.x && !w->pos.z);
    task->step(task);ACHECK(w->pos.x==.5f && w->pos.z==.5f && w->pos.y==3 && w->event->path_frame==.5f);
    event_paths_clear(w);object.evalflags=NJD_EVAL_UNIT_POS|NJD_EVAL_UNIT_ANG|NJD_EVAL_UNIT_SCL|NJD_EVAL_BREAK;
    object.scl[0]=object.scl[1]=object.scl[2]=1;motion.nbFrame=4;
    event_motions_add_action(w,&action,0,.5f,EVENT_REPEAT,0);
    for(int flags=0;flags<4;flags++){
        w->event->flags=flags;w->pos=(NJS_POINT3){0,12,0};w->ang.x=123;w->ang.z=456;
        Float prior=w->event->motion_frame;task->step(task);
        ACHECK(w->pos.y==((flags&EVENT_GROUND)?3:12));
        ACHECK(w->ang.x==((flags&EVENT_SLOPE)?0:123) && w->ang.z==((flags&EVENT_SLOPE)?0:456));
        ACHECK(w->event->motion_frame==prior+.5f && !collision_object_count);
        njGetMatrix(&after);ACHECK(!memcmp(before,after,sizeof(before)));
    }
    w->collision->shapes->radius=2;task->step(task);
    ACHECK(collision_object_count==1 && w->collision->owner==task);collision_clear_lists();
done:
    collision_clear_lists();if(task)task_destroy(task);actor_world_end(&state);njSetMatrix(0,&before);
#undef ACHECK
    return result;
}
struct actor_observation {NJS_POINT3 position;struct angles angles;Float floor,motion_frame;Sint32 checks;};
/* The caller retains the actual action/model/texture leases, reserves its full
 * original-renderer bound and owns recording retirement. Actor destruction is
 * deliberate before GPU submission: copied geometry must not borrow the task. */
__declspec(dllexport) int jp_test_event_actor_scene(NJS_ACTION *action,NJS_TEXLIST *textures,Float frame,int sloped,struct actor_observation *out){
    struct actor_world state;struct task *task=0;struct task_work *w=0;struct angles slope={0};
    NJS_MATRIX before,after;Float floor;int result=0,checks=0;
#define SCHECK(x) do{if(!(x)){result=__LINE__;goto done;}checks++;}while(0)
    actor_world_begin(&state,sloped);njGetMatrix(&before);
    SCHECK(action && action->object && action->motion && textures && out && !collision_object_count);
    task=event_actor_create();SCHECK(task && task->work && task->work->event && task->work->collision);w=task->work;
    w->pos=(NJS_POINT3){1,16,2};w->ang.y=0;w->event->offset=(NJS_POINT3){1,2,0};w->event->shadow=1.25f;
    w->collision->shapes->radius=2;floor=ground_below(w->pos.x,w->pos.y,w->pos.z,&slope);
    SCHECK(floor==(sloped?4:3));event_motions_add_action(w,action,textures,.5f,EVENT_REPEAT,0);w->event->motion_frame=frame;
    task->step(task);SCHECK(w->pos.y==floor && w->ang.x==slope.x && w->ang.z==slope.z);
    SCHECK(w->event->motion_frame==frame+.5f && w->event->motions);
    SCHECK(collision_object_count==1 && w->collision->owner==task);
    njGetMatrix(&after);SCHECK(!memcmp(before,after,sizeof(before)));
    if(frame_step==0)SCHECK(jp_shadow_draw_status()==0);
    out->position=w->pos;out->angles=w->ang;out->floor=floor;out->motion_frame=w->event->motion_frame;out->checks=checks;
done:
    collision_clear_lists();if(task)task_destroy(task);actor_world_end(&state);njSetMatrix(0,&before);
#undef SCHECK
    return result;
}
