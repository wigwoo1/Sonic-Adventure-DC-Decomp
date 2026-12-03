/* Private fixtures keep original script waits on native fibers, never Python
 * callbacks. Borrowed static paths remain alive for every queued use. */
#include <string.h>
#undef NULL
#include "event/event.h"
#include "event/play.h"
#include "player/player.h"
#include "collision/collision.h"
#include "system/bitmap.h"
#include "system/thread.h"
static int position_checks;
__declspec(dllexport) int jp_test_event_position_checks(void){return position_checks;}
__declspec(dllexport) int jp_test_event_positions(void)
{
    struct task tasks[PLAYER_COUNT]={0};struct task_work work[PLAYER_COUNT]={0};
    struct event_work events[PLAYER_COUNT]={0};struct collision_work collision[PLAYER_COUNT]={0};
    struct task *saved_tasks[PLAYER_COUNT];struct task_work *saved_work[PLAYER_COUNT];
    Uint8 saved_index[PLAYER_COUNT];NJS_POINT3 saved_pos[PLAYER_HISTORY_STEPS][PLAYER_COUNT],expected[PLAYER_HISTORY_STEPS][PLAYER_COUNT];
    Angle saved_ang[PLAYER_HISTORY_STEPS][PLAYER_COUNT][3];int result=0;position_checks=0;
    memcpy(saved_tasks,player_tasks,sizeof saved_tasks);memcpy(saved_work,player_work,sizeof saved_work);
    memcpy(saved_index,player_history_index,sizeof saved_index);memcpy(saved_pos,player_history_pos,sizeof saved_pos);memcpy(saved_ang,player_history_ang,sizeof saved_ang);
    memset(player_history_pos,0x5a,sizeof saved_pos);memcpy(expected,player_history_pos,sizeof expected);
    for(int i=0;i<PLAYER_COUNT;i++){
        tasks[i].work=&work[i];work[i].event=&events[i];work[i].collision=&collision[i];collision[i].kind=COLLISION_PLAYER;
        PLAYER_VARS(&work[i])->player=(Uint8)(PLAYER_COUNT-1-i);player_tasks[i]=&tasks[i];player_work[i]=&work[i];player_history_index[i]=(Uint8)(251+i);
    }
#define PCHECK(x) do{if(!(x)){result=__LINE__;goto done;}position_checks++;}while(0)
    for(int i=0;i<PLAYER_COUNT;i++){
        PCHECK(event_get_player(i)==&tasks[i]);NJS_POINT3 pos={(Float)(i+1),(Float)(-i-2),(Float)(i*3+4)};
        event_set_pos(&tasks[i],pos.x,pos.y,pos.z);int player=PLAYER_COUNT-1-i;expected[player_history_index[player]][player]=pos;
        PCHECK(!memcmp(&work[i].pos,&pos,sizeof pos));
        PCHECK(!memcmp(player_history_pos,expected,sizeof expected)&&!memcmp(player_history_ang,saved_ang,sizeof saved_ang));
        PCHECK(player_history_index[i]==(Uint8)(251+i));
    }
    work[0].collision=NULL;event_set_pos(&tasks[0],11,12,13);PCHECK(work[0].pos.x==11&&work[0].pos.y==12&&work[0].pos.z==13&&!memcmp(player_history_pos,expected,sizeof expected));
    work[0].collision=&collision[0];collision[0].kind=COLLISION_OBJECT;event_set_pos(&tasks[0],21,22,23);
    PCHECK(work[0].pos.x==21&&work[0].pos.y==22&&work[0].pos.z==23&&!memcmp(player_history_pos,expected,sizeof expected));
    player_tasks[3]=NULL;PCHECK(event_get_player(3)==NULL);
    event_set_pos(NULL,1,2,3);event_play_path(NULL,NULL,1,0);event_clear_paths(NULL);event_wait_paths(NULL);event_wait_motions(NULL);fun_8c04d0c6(NULL,1);
    PCHECK(!memcmp(player_history_pos,expected,sizeof expected)&&!memcmp(player_history_ang,saved_ang,sizeof saved_ang));
    fun_8c04d0c6(&tasks[0],17);PCHECK(events[0].unk_01==17);fun_8c04d0c6(&tasks[0],0);PCHECK(!events[0].unk_01);
done:
    memcpy(player_tasks,saved_tasks,sizeof saved_tasks);memcpy(player_work,saved_work,sizeof saved_work);
    memcpy(player_history_index,saved_index,sizeof saved_index);memcpy(player_history_pos,saved_pos,sizeof saved_pos);memcpy(player_history_ang,saved_ang,sizeof saved_ang);
#undef PCHECK
    return result;
}
struct controls_thread_data {void *event;struct bitmap window;};
static struct task *controlled;
static int phase,kind;
static struct event_path_point points[4]={0};
static struct event_path path={4,points};
static void controls_entry(void)
{
    struct controls_thread_data *data=thread_get_data(NULL);data->window.mode=BITMAP_EVENT;phase=1;
    if(kind==0||kind==2)event_wait_paths(controlled);else event_wait_motions(controlled);
    phase=2;
}
struct controls_observation {Sint32 phase,paths,motions,previous;NJS_POINT3 pos;Float path_frame,motion_frame;};
__declspec(dllexport) int jp_test_event_controls_start(int mode,int flags,NJS_ACTION *action)
{
    if(controlled||mode<0||mode>3||((mode==1)&&!action))return 0;
    controlled=event_actor_create();if(!controlled)return 0;kind=mode;phase=0;event_set_flags(controlled,0);event_set_pos(controlled,10,20,30);
    for(int i=0;i<4;i++){points[i].ang_x=points[i].ang_y=points[i].ang_z=0;points[i].pos=(NJS_POINT3){(Float)(i*2+1),(Float)(i*2+2),(Float)(i*2+3)};}
    if(mode==0)event_play_path(controlled,&path,1,flags);
    else if(mode==1)event_play_action(controlled,action,NULL,8,flags,0);
    if(!thread_create((void *)controls_entry,NULL,sizeof(struct controls_thread_data))){task_destroy(controlled);controlled=NULL;return 0;}
    return 1;
}
__declspec(dllexport) void jp_test_event_controls_step(void){if(controlled)controlled->step(controlled);}
__declspec(dllexport) void jp_test_event_controls_clear(void)
{if(controlled){if(kind==0||kind==2)event_clear_paths(controlled);else event_clear_motions(controlled);}}
__declspec(dllexport) void jp_test_event_controls_stop(void)
{if(controlled){task_destroy(controlled);controlled=NULL;}phase=0;}
__declspec(dllexport) void jp_test_event_controls_observe(struct controls_observation *out)
{
    struct controls_observation v={0};v.phase=phase;
    if(controlled){struct event_work *e=controlled->work->event;v.paths=e->paths!=NULL;v.motions=e->motions!=NULL;v.previous=e->previous!=NULL;v.pos=controlled->work->pos;v.path_frame=e->path_frame;v.motion_frame=e->motion_frame;}
    if(out)*out=v;
}
