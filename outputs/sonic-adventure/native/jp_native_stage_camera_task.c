/* Game-thread attachment of the real scheduled camera to loaded stage data.
 * Keep Windows and the SDK's overlapping declarations in separate units. */
#include <stddef.h>
#include <stdint.h>
#include <windows.h>
struct task;
struct task_work;
struct player;
struct resource_view {const void *data;size_t bytes;};
int jp_stage_resources_get(unsigned,struct resource_view *);
unsigned short stage_get_stage_act(void);
struct task *jp_camera_create_owned(void);
struct task *jp_camera_task_owner(void);
unsigned long long jp_camera_task_generation(void);
int jp_camera_task_kind(void);
void task_destroy(struct task *);
extern struct task_work *player_work[];
extern struct player *player_records[];
extern struct task_work *camera_work;
static struct task *attached_camera;
static unsigned long long attached_generation;
static DWORD attached_thread;

__declspec(dllexport) int jp_stage_camera_task_start(void)
{
    struct resource_view view;
    if(attached_camera || jp_camera_task_owner() || camera_work ||
       !player_work[0] || !player_records[0] || stage_get_stage_act()>>8!=1 ||
       jp_stage_resources_get(0,&view))return -1;
    struct task *camera=jp_camera_create_owned();
    if(!camera)return -1;
    attached_camera=camera;attached_generation=jp_camera_task_generation();
    attached_thread=GetCurrentThreadId();return 0;
}

__declspec(dllexport) int jp_stage_camera_task_stop(void)
{
    if(!attached_camera)return 0;
    if(attached_thread!=GetCurrentThreadId())return -1;
    struct task *current=jp_camera_task_owner();
    if(current && (current!=attached_camera ||
                   jp_camera_task_generation()!=attached_generation))return -1;
    if(current)task_destroy(current);
    attached_camera=NULL;attached_generation=0;attached_thread=0;return 0;
}

/* A host can observe stale external destruction without borrowing task memory. */
__declspec(dllexport) int jp_stage_camera_task_live(void)
{
    if(!attached_camera)return 0;
    if(attached_thread!=GetCurrentThreadId())return -1;
    return jp_camera_task_owner()==attached_camera &&
           jp_camera_task_generation()==attached_generation && jp_camera_task_kind()==1;
}
