/* Original queue ownership tested against native task records and heap. */
#include <string.h>
#include "system/task.h"
#include "event/event.h"
#define CHECK(ok,code) do { if(!(ok)){result=(code);goto done;} } while(0)
__declspec(dllexport) int jp_test_event_queues(void) {
    struct task *task=task_create(TASK_WORK,1,0);
    struct event_work *event;
    NJS_OBJECT object={0};NJS_MOTION motion={0};NJS_ACTION action={&object,&motion};
    NJS_TEXLIST textures={0};struct event_path paths[2]={{0},{0}};
    int result=0;
    CHECK(task!=0,1);event_alloc(task->work);event=task->work->event;
    CHECK(event && event->flags==(EVENT_GROUND|EVENT_SLOPE) && !event->motions && !event->paths,2);
    event->look=EVENT_LOOK_POINT;event_alloc(task->work);
    CHECK(task->work->event==event && event->look==EVENT_LOOK_POINT,3);
    event_motions_add_action(task->work,&action,&textures,1.5F,EVENT_REPEAT,7);
    event_motions_add(task->work,&object,&motion,0,0.5F,0,3);
    CHECK(event->motions && event->motions->next && !event->motions->next->next,4);
    CHECK(event->motions->action.object==&object && event->motions->action.motion==&motion &&
          event->motions->texlist==&textures && event->motions->speed==1.5F &&
          event->motions->flags==EVENT_REPEAT && event->motions->blend==7,5);
    CHECK(!event->motions->next->texlist && event->motions->next->speed==0.5F &&
          event->motions->next->blend==3 && event->motions->next->action.motion==&motion,6);
    task->work->pos.x=12;task->work->pos.y=34;task->work->pos.z=56;
    event_paths_add(task->work,&paths[0],2.0F,EVENT_FROM_HERE);
    task->work->pos.x=99;event_paths_add(task->work,&paths[1],0.25F,EVENT_REPEAT);
    CHECK(event->origin.x==12 && event->origin.y==34 && event->origin.z==56,7);
    CHECK(event->paths && event->paths->path==&paths[0] && event->paths->speed==2.0F &&
          event->paths->flags==EVENT_FROM_HERE && event->paths->next &&
          event->paths->next->path==&paths[1] && event->paths->next->speed==0.25F &&
          event->paths->next->flags==EVENT_REPEAT && !event->paths->next->next,8);
    /* A completed motion remains owned in previous while the next blends. */
    event->previous=event->motions;event->motions=event->motions->next;
    event->previous->next=0;event->motion_frame=3;event->path_frame=8;
    event_motions_clear(task->work);event_paths_clear(task->work);
    CHECK(!event->motions && !event->previous && !event->paths && !event->motion_frame && !event->path_frame,9);
    event_motions_clear(task->work);event_paths_clear(task->work);
    event_paths_add(task->work,&paths[0],1,0);
    CHECK(!event->origin.x && !event->origin.y && !event->origin.z,10);
    event_free(task->work);event_free(task->work);CHECK(!task->work->event,11);
    /* Task destruction must release newly populated queues without explicit clear. */
    event_alloc(task->work);event_motions_add_action(task->work,&action,0,1,0,0);
    event_paths_add(task->work,&paths[1],1,0);
done:
    if(task)task_destroy(task);
    return result;
}
