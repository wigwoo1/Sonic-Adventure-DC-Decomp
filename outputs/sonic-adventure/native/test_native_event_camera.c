/* Private integration fixture: original camera functions and actual native
 * fibers/tasks. Bounded test mode tables are not production fallbacks. */
#include <string.h>
#undef NULL
#include "event/event.h"
#include "event/play.h"
#include "camera/camera.h"
#include "system/bitmap.h"
#include "system/thread.h"
int jp_test_event_camera_hold(int);
static struct task *holder,*anchor;
static struct {
    struct task_work *work;
    struct event_camera event;
    struct camera_control control;
    struct camera_adjust_work adjust;
    struct camera_state state;
    struct camera_mode *modes;
    struct camera_adjust_mode *adjusts;
    struct camera_collision *collisions;
    Sint32 *collision_count,restore_mode,restore_adjust;
    Sint16 mode_count,adjust_count;
    Uint32 restored_steps;
    int hold;
    NJS_SCREEN screen;
} saved;
static struct camera_mode modes[2];
static struct camera_adjust_mode adjusts[1];
static struct camera_collision collisions[2];
static Sint32 collision_count=1;
static void fixture_normal(struct camera_view *v){(void)v;}
static void fixture_adjust(struct task_work *w,struct task_work *l,struct camera_adjust_work *a){(void)w;(void)l;(void)a;}
static int checks;
static int close_value(Float a,Float b){Float d=a-b;if(d<0)d=-d;return d<.01f;}
static int close_pos(NJS_POINT3 *p,Float x,Float y,Float z){return close_value(p->x,x)&&close_value(p->y,y)&&close_value(p->z,z);}
static void seed(void){memset(&event_camera,0,sizeof event_camera);jp_test_event_camera_hold(0);}
__declspec(dllexport) unsigned jp_test_event_camera_bytes(void){return sizeof event_camera;}
__declspec(dllexport) int jp_test_event_camera_checks(void){return checks;}
__declspec(dllexport) int jp_test_event_camera_begin(void)
{
    if(holder)return 0;
    saved.work=camera_work;saved.event=event_camera;saved.control=camera_control_record;saved.adjust=camera_adjust_record;saved.state=camera_state_record;
    saved.modes=camera_modes;saved.adjusts=camera_adjusts;saved.collisions=camera_collisions;saved.collision_count=camera_collision_count;
    saved.restore_mode=camera_restore_mode;saved.restore_adjust=camera_restore_adjust;saved.mode_count=camera_mode_count;saved.adjust_count=camera_adjust_count;
    saved.restored_steps=camera_restored_steps;saved.hold=jp_test_event_camera_hold(0);saved.screen=_nj_screen_;
    holder=task_create(TASK_WORK,0,NULL);if(!holder)return 0;anchor=task_alloc(6,NULL);if(!anchor){task_destroy(holder);holder=NULL;return 0;}
    camera_work=holder->work;memset(modes,0,sizeof modes);memset(adjusts,0,sizeof adjusts);memset(collisions,0,sizeof collisions);
    modes[1].step=fixture_normal;modes[1].type=CAMERA_AT_ANGLES;adjusts[0].step=fixture_adjust;
    camera_modes=modes+1;camera_adjusts=adjusts;camera_collisions=collisions+1;camera_collision_count=&collision_count;camera_mode_count=camera_adjust_count=1;
    memset(&camera_control_record,0,sizeof camera_control_record);memset(&camera_adjust_record,0,sizeof camera_adjust_record);
    camera_control_record.level=CAMERA_LEVEL_NORMAL;camera_control_record.collision=0;camera_control_record.mode=0;
    camera_control_record.step=fixture_normal;camera_control_record.type=CAMERA_AT_ANGLES;camera_control_record.adjust_step=fixture_adjust;
    camera_restore_mode=-1;camera_restore_adjust=0;seed();return 1;
}
__declspec(dllexport) int jp_test_event_camera_sync(void)
{
    struct event_camera before=event_camera;struct camera_state old_state=camera_state_record;struct task_work old_work=*camera_work;
    NJS_SCREEN screen=_nj_screen_;NJS_MATRIX matrix,after;njGetMatrix(&matrix);int old_hold=jp_test_event_camera_hold(0),result=0;checks=0;
    struct task target={0};struct task_work work={0};target.work=&work;work.pos=(NJS_POINT3){10,20,30};
    struct event_camera_key keys[4]={{0}};struct event_camera_path path={0};path.count=4;path.keys=keys;
#define KCHECK(x) do{if(!(x)){result=__LINE__;goto done;}checks++;}while(0)
    seed();event_camera.pos=event_camera.pos_to=(NJS_POINT3){0,4,-8};event_camera_set_pos(EVENT_EASE_LINEAR,4,8,12,0);
    KCHECK(event_camera.pos_steps==4&&!event_camera.pos_step&&event_camera.pos.x==0);
    for(int i=1;i<=4;i++){
        camera_step_event(NULL);KCHECK(close_pos(&event_camera.pos,2*i,4+2*i,-8+2*i));
        KCHECK(!memcmp(&camera_work->pos,&event_camera.pos,sizeof(NJS_POINT3))&&!memcmp(&camera_state_record.pos,&event_camera.pos,sizeof(NJS_POINT3)));
    }
    seed();event_camera_set_pos(EVENT_EASE_LINEAR,0,1,2,3);KCHECK(close_pos(&event_camera.pos,1,2,3));
    event_camera_set_pos((enum event_ease)255,2,9,10,11);event_camera_step();KCHECK(close_pos(&event_camera.pos,5,6,7));
    seed();event_camera_set_pos(EVENT_EASE_SMOOTH,4,8,0,0);event_camera_step();KCHECK(event_camera.pos.x>0&&event_camera.pos.x<2);
    event_camera_step();KCHECK(close_value(event_camera.pos.x,4));event_camera_step();KCHECK(event_camera.pos.x>6&&event_camera.pos.x<8);event_camera_step();KCHECK(close_value(event_camera.pos.x,8));
    seed();event_camera_set_ang(EVENT_EASE_LINEAR,4,0x2000,-0x2000,0x1000);
    for(int i=1;i<=4;i++){camera_step_event(NULL);KCHECK(event_camera.ang.x==i*0x800&&event_camera.ang.y==-i*0x800&&event_camera.ang.z==i*0x400);KCHECK(camera_state_record.ang_y==event_camera.ang.y&&camera_work->ang.y==event_camera.ang.y);}
    seed();event_camera.ang.y=0xfff0;event_camera_set_ang(EVENT_EASE_LINEAR,2,0,0x10,0);
    event_camera_step();KCHECK(event_camera.ang.y==0x10000);event_camera_step();KCHECK(event_camera.ang.y==0x10010);event_camera_step();KCHECK(event_camera.ang.y==0x10);
    event_camera_set_ang(EVENT_EASE_LINEAR,0,11,22,33);KCHECK(event_camera.ang.x==11&&event_camera.ang.y==22&&event_camera.ang.z==33);
    seed();event_camera_set_pos_offset(EVENT_EASE_LINEAR,0,&target,1,2,3);KCHECK(close_pos(&event_camera.pos,11,22,33));
    work.ang.y=0x4000;event_camera_set_pos_heading(EVENT_EASE_LINEAR,0,&target,1,2,3);KCHECK(close_pos(&event_camera.pos,11,22,33));
    event_camera_set_pos_local(EVENT_EASE_LINEAR,0,&target,1,2,3);KCHECK(close_pos(&event_camera.pos,11,22,33));
    work.ang.y=0;event_camera_set_pos_heading(EVENT_EASE_LINEAR,0,&target,1,2,3);NJS_POINT3 heading=event_camera.pos;
    event_camera_set_pos_local(EVENT_EASE_LINEAR,0,&target,1,2,3);KCHECK(close_pos(&event_camera.pos,heading.x,heading.y,heading.z)&&close_value(heading.y,22));
    Float dx=heading.x-10,dz=heading.z-30;KCHECK(close_value(dx*dx+dz*dz,10));
    seed();event_camera.pos=event_camera.pos_to=(NJS_POINT3){1,2,3};work.ang=(struct angles){0};work.pos=(NJS_POINT3){10,20,30};
    event_camera_follow(&target);work.pos=(NJS_POINT3){13,25,37};event_camera_step();KCHECK(close_pos(&event_camera.pos,4,7,10)&&event_camera.follow==EVENT_CAMERA_FOLLOW);
    event_camera_follow_clear();work.pos.x+=10;event_camera_step();KCHECK(close_pos(&event_camera.pos,4,7,10)&&event_camera.follow==EVENT_CAMERA_FOLLOW_NONE);
    seed();work.pos=(NJS_POINT3){10,20,30};event_camera.pos=event_camera.pos_to=(NJS_POINT3){11,22,33};event_camera_follow_heading(&target);
    work.pos.x+=2;event_camera_step();KCHECK(close_pos(&event_camera.pos,13,22,33)&&event_camera.follow==EVENT_CAMERA_FOLLOW_HEADING);
    work.ang.y=0x4000;event_camera_step();dx=event_camera.pos.x-work.pos.x;dz=event_camera.pos.z-work.pos.z;
    KCHECK(close_value(dx*dx+dz*dz,10)&&close_value(event_camera.pos.y,22)&&event_camera.follow_ang.y==0x4000);
    seed();work.pos=(NJS_POINT3){10,20,30};work.ang=(struct angles){0};event_camera.pos=event_camera.pos_to=(NJS_POINT3){11,22,33};event_camera_follow_local(&target);
    work.ang.x=0x4000;event_camera_step();dx=event_camera.pos.x-10;Float dy=event_camera.pos.y-20;dz=event_camera.pos.z-30;
    KCHECK(close_value(dx*dx+dy*dy+dz*dz,14)&&event_camera.follow==EVENT_CAMERA_FOLLOW_LOCAL&&event_camera.follow_ang.x==0x4000);
    seed();work.pos=(NJS_POINT3){10,20,30};event_camera_orbit(EVENT_EASE_LINEAR,2,&target,3,0,0,0,0,0,0,4,8);
    event_camera_step();KCHECK(close_pos(&event_camera.pos,10,23,36)&&event_camera.orbit_step==1);
    event_camera_step();KCHECK(close_pos(&event_camera.pos,10,23,38)&&event_camera.orbit_step==2);event_camera_step();KCHECK(close_pos(&event_camera.pos,10,23,38));
    seed();event_camera.pos=event_camera.pos_to=(NJS_POINT3){0,0,10};event_camera_look_at(EVENT_EASE_LINEAR,0,0,0,0,0x100);
    KCHECK(event_camera.look==EVENT_CAMERA_LOOK_POINT&&event_camera.ang.x==0&&event_camera.ang.y==0&&event_camera.ang.z==0x100);
    work.pos=(NJS_POINT3){0,0,0};work.ang=(struct angles){0};event_camera_look_at_task(EVENT_EASE_LINEAR,0,&target,0,10,0,0x300);
    KCHECK(event_camera.look==EVENT_CAMERA_LOOK_TASK&&event_camera.ang.x>=0x1ffe&&event_camera.ang.x<=0x2002&&event_camera.ang.y==0&&event_camera.ang.z==0x300);
    event_camera_look_clear();struct angles angle=event_camera.ang_to;work.pos=(NJS_POINT3){20,30,40};event_camera_step();KCHECK(!memcmp(&angle,&event_camera.ang_to,sizeof angle));
    seed();event_camera_set_pos(EVENT_EASE_LINEAR,2,10,0,0);jp_test_event_camera_hold(1);event_camera_step();KCHECK(!event_camera.pos_step&&!event_camera.pos.x);
    jp_test_event_camera_hold(0);event_camera_step();KCHECK(event_camera.pos_step==1&&event_camera.pos.x==5);
    seed();event_camera.fov=0x4000;event_camera_set_fov(EVENT_EASE_LINEAR,4,0x2000);
    for(int i=1;i<=4;i++){event_camera_step();KCHECK(event_camera.fov==0x4000-i*0x800&&event_camera.fov_step==i&&_nj_screen_.dist>0);}
    Float distance=_nj_screen_.dist;event_camera_set_fov(EVENT_EASE_LINEAR,0,0x1000);event_camera_step();KCHECK(event_camera.fov==0x2000&&_nj_screen_.dist==distance);
    seed();for(int i=0;i<4;i++){keys[i].pos=(NJS_POINT3){8*i,4*i,-8*i};keys[i].ang_y=(Sint16)(i*0x1000);}
    event_camera_set_path(&path,.5f);
    for(int i=0;i<6;i++){camera_step_event(NULL);KCHECK(close_pos(&event_camera.pos,4*i,2*i,-4*i)&&event_camera.ang.y==i*0x800);KCHECK(event_camera.follow==(i==5?EVENT_CAMERA_FOLLOW_NONE:EVENT_CAMERA_FOLLOW_PATH));}
    KCHECK(event_camera.path_frame==3);njGetMatrix(&after);KCHECK(!memcmp(matrix,after,sizeof matrix));
done:
    event_camera=before;camera_state_record=old_state;*camera_work=old_work;_nj_screen_=screen;njSetMatrix(NULL,&matrix);jp_test_event_camera_hold(old_hold);
#undef KCHECK
    return result;
}
struct event {void (*entry)(int);struct thread *thread;int number;};
struct fixture_thread {struct event *event;struct bitmap window;int program;};
static struct event events[2]={{0},{0}};
static int phase[2],command[2];
static struct event_camera_key thread_keys[3]={{0}};
static struct event_camera_path thread_path={0};
static void entry(void)
{
    struct fixture_thread *data=thread_get_data(NULL);int which=data->event==&events[0]?0:1;
    data->window.mode=BITMAP_EVENT;event_camera_take();phase[which]=1;
    if(data->program>=2){event_camera_set_path(&thread_path,1);event_camera_wait_path();}
    else while(!command[which])thread_yield();
    event_camera_release();phase[which]=2;
}
__declspec(dllexport) int jp_test_event_camera_start(int program)
{
    if(!holder||program<0||program>3)return 0;int which=program==1?1:0;phase[which]=command[which]=0;
    if(program>=2){memset(thread_keys,0,sizeof thread_keys);for(int i=0;i<3;i++)thread_keys[i].pos.x=8*i;thread_path.count=3;thread_path.keys=thread_keys;}
    struct thread *t=thread_create((void *)entry,NULL,sizeof(struct fixture_thread));if(!t)return 0;
    struct fixture_thread *data=thread_get_data(t);data->event=&events[which];data->program=program;return 1;
}
__declspec(dllexport) void jp_test_event_camera_command(int which){if(which>=0&&which<2)command[which]=1;}
__declspec(dllexport) void jp_test_event_camera_step(void)
{if(camera_control_record.level==CAMERA_LEVEL_EVENT&&camera_control_record.step)camera_control_record.step(NULL);}
struct camera_observation {int phase[2],owner,level,path;NJS_POINT3 pos;struct angles ang;Angle fov;};
__declspec(dllexport) void jp_test_event_camera_observe(struct camera_observation *out)
{
    struct camera_observation v={0};v.phase[0]=phase[0];v.phase[1]=phase[1];v.owner=event_camera.owner==&events[0]?1:event_camera.owner==&events[1]?2:event_camera.owner?-1:0;
    v.level=camera_control_record.level;v.path=event_camera.follow==EVENT_CAMERA_FOLLOW_PATH;v.pos=event_camera.pos;v.ang=event_camera.ang;v.fov=event_camera.fov;
    if(out)*out=v;
}
__declspec(dllexport) int jp_test_event_camera_end(void)
{
    if(!holder)return 0;int tasks=0;
    while(anchor->prev){struct task *t=anchor->prev;t->step(t);if(t->step!=task_destroy)return -1;t->step(t);tasks++;}
    task_destroy(anchor);anchor=NULL;task_destroy(holder);holder=NULL;
    camera_work=saved.work;event_camera=saved.event;camera_control_record=saved.control;camera_adjust_record=saved.adjust;camera_state_record=saved.state;
    camera_modes=saved.modes;camera_adjusts=saved.adjusts;camera_collisions=saved.collisions;camera_collision_count=saved.collision_count;
    camera_restore_mode=saved.restore_mode;camera_restore_adjust=saved.restore_adjust;camera_mode_count=saved.mode_count;camera_adjust_count=saved.adjust_count;camera_restored_steps=saved.restored_steps;
    jp_test_event_camera_hold(saved.hold);_nj_screen_=saved.screen;return tasks;
}
