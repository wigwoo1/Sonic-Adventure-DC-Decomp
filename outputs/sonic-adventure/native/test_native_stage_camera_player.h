/* Typed test snapshot for camera-only stage integration. The original player
 * lifecycle is separately audited; this is not its replacement implementation. */
#include <string.h>
static struct task *camera_fixture_player;
__declspec(dllexport) int jp_test_stage_camera_player_begin(const NJS_POINT3 *pos)
{
    if(camera_fixture_player || !pos || player_work[0] || player_records[0] ||
       player_tasks[0] || player_motion[0])return -1;
    struct task *task=task_create(TASK_WORK|TASK_MOTION,TASK_UNLINKED,NULL);
    if(!task)return -1;
    struct player *record=heap_calloc(1,sizeof *record);
    if(!record){task_destroy(task);return -1;}
    record->consts=character_constants[0];record->anim.speed=&record->speed.x;
    record->anim.pace=&record->action_speed;task->motion->record=record;
    task->work->pos=*pos;task->work->flags=PLAYER_ON_LAND;
    task->work->scl=(NJS_VECTOR){1,1,1};task->motion->gravity=1;
    player_tasks[0]=camera_fixture_player=task;player_work[0]=task->work;
    player_motion[0]=task->motion;player_records[0]=record;
    for(int i=0;i<PLAYER_HISTORY_STEPS;i++)player_set_history(0,i,&task->work->pos,&task->work->ang);
    return 0;
}
__declspec(dllexport) int jp_test_stage_camera_player_move(const NJS_POINT3 *pos)
{
    if(!camera_fixture_player || !pos)return -1;
    NJS_POINT3 previous;struct angles ang;
    player_get_history(0,1,&previous,&ang);player_set_history(0,2,&previous,&ang);
    player_set_history(0,1,&player_work[0]->pos,&player_work[0]->ang);
    player_work[0]->pos=*pos;player_set_history(0,0,&player_work[0]->pos,&player_work[0]->ang);return 0;
}
__declspec(dllexport) int jp_test_stage_camera_player_end(void)
{
    if(!camera_fixture_player)return 0;
    if(camera_work || jp_camera_task_owner())return -1;
    heap_free(player_records[0]);camera_fixture_player->motion->record=NULL;
    player_records[0]=NULL;player_motion[0]=NULL;player_work[0]=NULL;player_tasks[0]=NULL;
    task_destroy(camera_fixture_player);camera_fixture_player=NULL;return 0;
}
