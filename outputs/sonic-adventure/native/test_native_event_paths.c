#include "system/task.h"
#include "event/event.h"
#include "player/player.h"
static int path_checks;
extern Float FracInt;
__declspec(dllexport) int jp_test_event_paths_checks(void){return path_checks;}
__declspec(dllexport) int jp_test_event_paths(void){
    struct task *task=task_create(TASK_WORK,1,0);struct task_work *w=0;
    struct event_path_point points[3]={{0},{0},{0}};
    struct event_path path={3,points};struct task_motion motion={0},*saved=player_motion[7];
    int result=0;Float saved_fraction_integer=FracInt;path_checks=0;
#define PCHECK(x) do{if(!(x)){result=__LINE__;goto done;}path_checks++;}while(0)
    PCHECK(task!=0);w=task->work;event_alloc(w);w->event->flags=0;
    points[0].pos=(NJS_POINT3){0,10,0};points[1].pos=(NJS_POINT3){10,20,30};points[2].pos=(NJS_POINT3){20,30,60};
    PCHECK(njFraction(2.75f)==0.75f && njFraction(-2.75f)==-0.75f);
    event_paths_step(w);PCHECK(!w->event->paths); /* Empty queue is harmless. */
    event_paths_add(w,&path,0.5f,0);
    event_paths_step(w);PCHECK(w->pos.x==0 && w->pos.y==10 && w->event->path_frame==0.5f);
    event_paths_step(w);PCHECK(w->pos.x==5 && w->pos.y==15 && w->pos.z==15 && w->event->path_frame==1);
    event_paths_step(w);PCHECK(w->pos.x==10 && w->pos.y==20 && w->pos.z==30);
    event_paths_step(w);PCHECK(w->pos.x==15 && !w->event->paths && !w->event->path_frame);
    w->pos=(NJS_POINT3){100,200,300};event_paths_add(w,&path,0.5f,EVENT_FROM_HERE);
    event_paths_add(w,&path,1,0);
    for(int i=0;i<4;i++)event_paths_step(w);
    PCHECK(w->pos.x==115 && w->pos.y==225 && w->pos.z==345);
    PCHECK(w->event->origin.x==115 && w->event->paths!=0); /* Reads retired entry flags. */
    event_paths_step(w);PCHECK(w->pos.x==115 && w->pos.y==235 && w->pos.z==345);
    event_paths_clear(w);
    event_paths_add(w,&path,1,EVENT_REPEAT);
    for(int i=0;i<3;i++)event_paths_step(w);
    PCHECK(w->pos.x==20 && w->event->path_frame==0 && w->event->paths);
    event_paths_add(w,&path,1,0);
    for(int i=0;i<3;i++)event_paths_step(w);
    PCHECK(w->event->paths && !w->event->paths->next && !w->event->path_frame);
    event_paths_clear(w);
    w->id=PLAYER_ID;PLAYER_VARS(w)->player=7;player_motion[7]=&motion;
    event_paths_add(w,&path,0.5f,0);event_paths_step(w);
    PCHECK(motion.aim.y==w->ang.y && w->ang.y==32768);
done:
    player_motion[7]=saved;FracInt=saved_fraction_integer;if(task)task_destroy(task);
#undef PCHECK
    return result;
}
