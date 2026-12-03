/* Included privately in the original camera-owner TU. Synthetic bounded mode
 * tables exercise real manager bodies; they are not production fallbacks. */
static int camera_fixture_checks,camera_fixture_tasks;
static void camera_fixture_mode_a(struct camera_view *v){(void)v;}
static void camera_fixture_mode_b(struct camera_view *v){(void)v;}
static void camera_fixture_adjust_a(struct task_work *w,struct task_work *l,struct camera_adjust_work *a){(void)w;(void)l;(void)a;}
static void camera_fixture_adjust_b(struct task_work *w,struct task_work *l,struct camera_adjust_work *a){(void)w;(void)l;(void)a;}
static void camera_fixture_seed(void)
{
    memset(&camera_control_record,0,sizeof camera_control_record);memset(&camera_adjust_record,0,sizeof camera_adjust_record);
    camera_control->collision=0;camera_control->level=CAMERA_LEVEL_NORMAL;camera_control->mode=0;
    camera_control->type=camera_modes[0].type;camera_control->step=camera_modes[0].step;
    camera_control->adjust=0;camera_control->adjust_step=camera_adjusts[0].step;
    camera_control->flags=CAMERA_VIEW_GIVEN|CAMERA_ADJUST_WAITS;camera_control->steps=77;camera_adjust->steps=88;
    camera_restore_mode=-1;camera_restore_adjust=0;
}
static int camera_fixture_drain(struct task *anchor)
{
    int count=0;
    while(anchor->prev){
        struct task *t=anchor->prev;
        if(t->step!=camera_mode_change_step||!t->extra)return -1;
        t->step(t);if(t->step!=task_destroy||!t->extra)return -1;
        t->step(t);count++;camera_fixture_tasks++;
    }
    return count;
}
__declspec(dllexport) unsigned jp_test_camera_record_bytes(unsigned which)
{return which==0?sizeof camera_control_record:which==1?sizeof camera_adjust_record:which==2?sizeof camera_state_record:0;}
__declspec(dllexport) int jp_test_camera_override_checks(void){return camera_fixture_checks;}
__declspec(dllexport) int jp_test_camera_override_tasks(void){return camera_fixture_tasks;}
__declspec(dllexport) int jp_test_camera_overrides(void)
{
    struct camera_control saved_control=camera_control_record,old;
    struct camera_adjust_work saved_adjust=camera_adjust_record;
    struct camera_mode *saved_modes=camera_modes;struct camera_adjust_mode *saved_adjusts=camera_adjusts;
    struct camera_collision *saved_collisions=camera_collisions;
    Sint32 *saved_collision_count=camera_collision_count;Sint32 layout_count=1;
    Sint16 saved_mode_count=camera_mode_count,saved_adjust_count=camera_adjust_count;
    Sint32 saved_restore=camera_restore_mode,saved_restore_adjust=camera_restore_adjust,saved_start=camera_start_mode;
    Uint32 saved_steps=camera_steps,saved_restored=camera_restored_steps;Angle saved_perspective=camera_perspective;
    struct task_work *saved_take=camera_take_work;struct task_work debug_work={0};
    struct camera_mode modes[4]={0};struct camera_adjust_mode adjusts[2]={0};struct camera_collision layouts[2]={0};
    struct task *anchor=NULL,*older=NULL;int result=0;
    camera_fixture_checks=camera_fixture_tasks=0;
    /* Both native arrays retain a complete prefix record for original [-1]
     * slot reads. No fixture access goes outside its actual allocation. */
    modes[0].type=42;modes[1].step=camera_fixture_mode_a;modes[1].type=1;
    modes[2].step=camera_fixture_mode_b;modes[2].type=2;modes[3].step=camera_fixture_mode_a;modes[3].type=0;
    adjusts[0].step=camera_fixture_adjust_a;adjusts[1].step=camera_fixture_adjust_b;adjusts[1].waits=1;
    layouts[0].adjust=0;layouts[1].adjust=1;layouts[1].mode=0;
    camera_modes=modes+1;camera_adjusts=adjusts;camera_collisions=layouts+1;camera_collision_count=&layout_count;
    camera_mode_count=3;camera_adjust_count=2;
#define CCHECK(x) do{if(!(x)){result=__LINE__;goto done;}camera_fixture_checks++;}while(0)
    anchor=task_alloc(6,NULL);CCHECK(anchor);older=anchor->next;
    camera_set_start_mode(-1);CCHECK(camera_start_mode==-1);camera_set_restore_mode(-1,1);CCHECK(camera_restore_mode==-1&&camera_restore_adjust==1);
    camera_perspective=12345;CCHECK(camera_get_perspective()==12345);camera_steps=123;CCHECK(camera_get_steps()==123);camera_reset_steps();CCHECK(!camera_get_steps());
    camera_fixture_seed();CCHECK(!camera_at_event_level()&&!camera_at_comp_level()&&camera_get_mode()==0&&camera_get_adjust()==0);
    camera_set_adjust(1);CCHECK(camera_get_adjust()==1&&camera_control->adjust_step==camera_fixture_adjust_b&&!camera_adjust->steps);
    CCHECK(camera_control->flags==(CAMERA_VIEW_GIVEN|CAMERA_ADJUST_WAITS)&&!anchor->prev);
    camera_fixture_seed();camera_set_mode(1,0);
    CCHECK(camera_control->level==CAMERA_LEVEL_NORMAL&&camera_control->mode==1&&camera_control->collision==-1&&camera_control->step==camera_fixture_mode_b);
    CCHECK(camera_control->saved_mode[CAMERA_LEVEL_NORMAL]==0&&camera_control->saved_adjust[CAMERA_LEVEL_NORMAL]==1&&camera_control->saved_adjust_step[CAMERA_LEVEL_NORMAL]==camera_fixture_adjust_b);
    CCHECK(camera_control->type==2&&camera_control->changed&&!camera_adjust->steps&&(camera_control->flags&CAMERA_ADJUST_WAITS));
    CCHECK(camera_fixture_drain(anchor)==1);
    camera_control->level=CAMERA_LEVEL_EVENT;old=*camera_control;camera_set_mode(0,1);CCHECK(!memcmp(&old,camera_control,sizeof old)&&!anchor->prev);
    camera_fixture_seed();camera_override(camera_fixture_mode_b,1,7);
    CCHECK(camera_at_event_level()&&camera_control->mode==-1&&camera_control->collision==-1&&camera_control->type==7&&camera_control->step==camera_fixture_mode_b);
    CCHECK(camera_control->flags==(CAMERA_VIEW_GIVEN|CAMERA_ADJUST_WAITS)&&!camera_adjust->steps);
    CCHECK(camera_control->saved_level[CAMERA_LEVEL_EVENT]==CAMERA_LEVEL_NORMAL&&camera_control->saved_collision[CAMERA_LEVEL_EVENT]==0&&camera_control->saved_adjust[CAMERA_LEVEL_EVENT]==1);
    CCHECK(camera_fixture_drain(anchor)==1);old=*camera_control;camera_override(camera_fixture_mode_a,0,8);
    CCHECK(camera_control->saved_mode[CAMERA_LEVEL_EVENT]==old.saved_mode[CAMERA_LEVEL_EVENT]&&camera_control->saved_step[CAMERA_LEVEL_EVENT]==old.saved_step[CAMERA_LEVEL_EVENT]);
    CCHECK(camera_control->flags==CAMERA_VIEW_GIVEN&&camera_control->type==8&&camera_control->step==camera_fixture_mode_a&&camera_fixture_drain(anchor)==1);
    camera_restored_steps=99;camera_restore();CCHECK(camera_control->level==CAMERA_LEVEL_NORMAL&&camera_control->mode==0&&camera_control->collision==0&&camera_control->type==1);
    CCHECK(camera_control->adjust==1&&camera_control->adjust_step==camera_fixture_adjust_b&&!camera_control->steps&&!camera_adjust->steps&&!camera_restored_steps);
    CCHECK(camera_fixture_drain(anchor)==1);old=*camera_control;camera_restored_steps=81;camera_restore();CCHECK(!memcmp(&old,camera_control,sizeof old)&&!camera_restored_steps&&!anchor->prev);
    camera_fixture_seed();camera_override_mode(1,1);CCHECK(camera_at_event_level()&&camera_control->mode==1&&camera_control->step==camera_fixture_mode_b&&camera_control->type==2);
    CCHECK(camera_fixture_drain(anchor)==1);camera_restore();CCHECK(camera_fixture_drain(anchor)==1);
    camera_fixture_seed();camera_control->level=CAMERA_LEVEL_COMP;old=*camera_control;
    camera_override(camera_fixture_mode_b,0,7);camera_override_mode(1,0);CCHECK(camera_at_comp_level()&&!memcmp(&old,camera_control,sizeof old)&&!anchor->prev);
    camera_override_high(camera_fixture_mode_b,0,9);CCHECK(camera_control->level==CAMERA_LEVEL_COLI&&camera_control->saved_level[CAMERA_LEVEL_COLI]==CAMERA_LEVEL_COMP&&camera_control->type==9);
    CCHECK(camera_fixture_drain(anchor)==1);old=*camera_control;camera_override(camera_fixture_mode_a,1,4);CCHECK(!memcmp(&old,camera_control,sizeof old)&&!anchor->prev);
    camera_restore_high();CCHECK(camera_at_comp_level()&&camera_control->type==1&&camera_fixture_drain(anchor)==1);
    old=*camera_control;camera_restore_high();CCHECK(!memcmp(&old,camera_control,sizeof old)&&!anchor->prev);
    camera_fixture_seed();camera_override_mode_high(1,1);CCHECK(camera_control->level==CAMERA_LEVEL_COLI&&camera_get_mode()==1&&camera_control->type==2&&camera_get_adjust()==1);
    CCHECK(camera_fixture_drain(anchor)==1);camera_restore_high();CCHECK(camera_control->level==CAMERA_LEVEL_NORMAL&&camera_fixture_drain(anchor)==1);
    /* Nested custom EVENT mode -1 restores its type from the original
     * preceding mode-table record, not saved_type. Preserve that behavior. */
    camera_fixture_seed();camera_override(camera_fixture_mode_b,0,7);CCHECK(camera_fixture_drain(anchor)==1);
    camera_override_high(camera_fixture_mode_a,1,8);CCHECK(camera_control->saved_mode[CAMERA_LEVEL_COLI]==-1&&camera_control->saved_adjust[CAMERA_LEVEL_COLI]==0&&camera_fixture_drain(anchor)==1);
    camera_restore_high();CCHECK(camera_at_event_level()&&camera_control->mode==-1&&camera_control->step==camera_fixture_mode_b&&camera_control->type==42&&camera_fixture_drain(anchor)==1);
    camera_restore();CCHECK(camera_control->level==CAMERA_LEVEL_NORMAL&&camera_fixture_drain(anchor)==1);
    camera_fixture_seed();camera_take(&debug_work,camera_fixture_mode_b);
    CCHECK(camera_control->level==CAMERA_LEVEL_DEBUG&&camera_control->saved_level[CAMERA_LEVEL_DEBUG]==CAMERA_LEVEL_NORMAL&&camera_take_work==&debug_work);
    CCHECK(camera_control->saved_type[CAMERA_LEVEL_DEBUG]==1&&camera_control->type==CAMERA_BY_STEP&&camera_control->mode==-1&&camera_fixture_drain(anchor)==1);
    old=*camera_control;camera_override(camera_fixture_mode_a,0,9);camera_override_high(camera_fixture_mode_a,1,3);camera_override_mode_high(1,0);
    CCHECK(!memcmp(&old,camera_control,sizeof old)&&!anchor->prev);
    camera_take(&debug_work,camera_fixture_mode_a);CCHECK(camera_control->saved_type[CAMERA_LEVEL_DEBUG]==1&&camera_control->saved_level[CAMERA_LEVEL_DEBUG]==CAMERA_LEVEL_NORMAL&&camera_fixture_drain(anchor)==1);
    camera_release();CCHECK(camera_control->level==CAMERA_LEVEL_NORMAL&&camera_control->mode==0&&camera_control->step==camera_fixture_mode_a&&camera_control->adjust==0&&camera_control->flags==CAMERA_VIEW_GIVEN&&!anchor->prev);
    old=*camera_control;camera_release();CCHECK(!memcmp(&old,camera_control,sizeof old)&&!anchor->prev);
    camera_fixture_seed();camera_override(camera_fixture_mode_b,0,7);CCHECK(camera_fixture_drain(anchor)==1);camera_set_restore_mode(1,1);camera_restore();
    CCHECK(camera_control->level==CAMERA_LEVEL_NORMAL&&camera_get_mode()==1&&camera_get_adjust()==1&&camera_control->step==camera_fixture_mode_b&&camera_control->type==2);
    CCHECK(camera_fixture_drain(anchor)==2);CCHECK(anchor->next==older&&(!older||older->prev==anchor));
done:
    if(anchor){while(anchor->prev)task_destroy(anchor->prev);task_destroy(anchor);}
    camera_control_record=saved_control;camera_adjust_record=saved_adjust;
    camera_modes=saved_modes;camera_adjusts=saved_adjusts;camera_collisions=saved_collisions;camera_collision_count=saved_collision_count;
    camera_mode_count=saved_mode_count;camera_adjust_count=saved_adjust_count;camera_restore_mode=saved_restore;camera_restore_adjust=saved_restore_adjust;
    camera_start_mode=saved_start;camera_steps=saved_steps;camera_restored_steps=saved_restored;camera_perspective=saved_perspective;camera_take_work=saved_take;
#undef CCHECK
    return result;
}
