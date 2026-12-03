#include "system/task.h"
#include "event/event.h"
static int event_draw_checks;
__declspec(dllexport) int jp_test_event_draw_checks(void){return event_draw_checks;}
__declspec(dllexport) int jp_test_event_draw(void){
    struct task *t=task_create(TASK_WORK,1,0);struct task_work *w=0;
    NJS_OBJECT object={0};NJS_MOTION motion={0};NJS_ACTION action={&object,&motion};
    int result=0;event_draw_checks=0;
#define DCHECK(x) do{if(!(x)){result=__LINE__;goto done;}event_draw_checks++;}while(0)
    DCHECK(t!=0);w=t->work;event_alloc(w);
    object.scl[0]=object.scl[1]=object.scl[2]=1;motion.nbFrame=4;
    event_motions_draw(w);DCHECK(!w->event->motions);
    event_motions_add_action(w,&action,0,0.5f,0,0);
    event_motions_draw(w);DCHECK(w->event->motion_frame==0.5f);
    event_motions_draw(w);DCHECK(w->event->motion_frame==1);
    for(int i=0;i<4;i++)event_motions_draw(w);
    DCHECK(!w->event->motions && w->event->previous && !w->event->motion_frame);
    event_motions_add_action(w,&action,0,1,0,2);
    event_motions_draw(w);DCHECK(w->event->previous && w->event->motion_frame==1);
    event_motions_draw(w);DCHECK(!w->event->previous && !w->event->motion_frame);
    event_motions_clear(w);
    event_motions_add_action(w,&action,0,1,EVENT_REPEAT,0);
    for(int i=0;i<4;i++)event_motions_draw(w);
    DCHECK(w->event->motions && !w->event->previous && !w->event->motion_frame);
    event_motions_add_action(w,&action,0,1,0,0);
    for(int i=0;i<4;i++)event_motions_draw(w);
    DCHECK(w->event->motions && !w->event->motions->next && w->event->previous);
done:
    if(t)task_destroy(t);
#undef DCHECK
    return result;
}
