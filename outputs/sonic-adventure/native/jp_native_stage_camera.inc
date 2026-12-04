/* Included inside the authored Windows stage resource owner, after its state.
 * Keep SDK types out of the Windows header namespace; these pointer-free API
 * declarations match jp_native_camera_areas.h. Same-DLL calls share its owner. */
int jp_camera_area_import(unsigned area, const void *data, size_t bytes);
int jp_camera_area_select(unsigned stage_act);
int jp_camera_area_view(unsigned area, const void **data, size_t *bytes);
void jp_camera_areas_clear(void);
void stage_set_stage_act(unsigned char stage, unsigned char act);
unsigned short stage_get_stage_act(void);
static int stage_camera_owned;
static unsigned stage_camera_start_act;

#ifdef JP_STAGE_CAMERA_OWNED_TASK
struct task;
struct task_work;
struct task *jp_camera_task_owner(void);
int jp_camera_task_kind(void);
extern struct task_work *camera_work;
extern short camera_act;
void camera_change_act(short by);
static int stage_camera_task_borrowed(void)
{return jp_camera_task_owner()!=NULL || camera_work!=NULL;}
#endif

static int stage_camera_begin(void)
{
    const void *data;
    size_t bytes;
    if (stage_camera_owned) return -1;
    unsigned current = stage_get_stage_act();
    stage_camera_start_act = (current >> 8) == 1 ? current & 255u : 0;
    if (stage_camera_start_act >= 3) return -1;
    for (unsigned i = 0; i < 6; ++i)
        if (jp_camera_area_view(i, &data, &bytes) == 0) return -1;
    stage_camera_owned = 1;
    return 0;
}

static int stage_camera_import(void)
{
    for (unsigned i = 0; i < 3; ++i)
        if (jp_camera_area_import(i, decoded[4 + i].data, decoded[4 + i].bytes)) return -1;
    return 0;
}

static void stage_camera_release(void)
{
    if (!stage_camera_owned) return;
    jp_camera_areas_clear();
    stage_camera_owned = 0;
}

/* The caller retires prior camera borrowers before opening/closing resources.
 * Changing act keeps all three files alive and commits the original stage IDs
 * only after a valid loaded area has been selected. */
__declspec(dllexport) int jp_stage_resources_select_act(unsigned act)
{
    if (!ready || !stage_camera_owned || owner_thread != GetCurrentThreadId() || act >= 3)
        return -1;
#ifdef JP_STAGE_CAMERA_OWNED_TASK
    struct task *camera=jp_camera_task_owner();
    if ((camera && jp_camera_task_kind()!=1) || (!camera && camera_work))return -1;
#endif
    if (jp_camera_area_select(0x100u | act)) return -1;
    if (stage_get_stage_act() != (0x100u | act))
        stage_set_stage_act(1, (unsigned char)act);
#ifdef JP_STAGE_CAMERA_OWNED_TASK
    if(camera && camera_act!=(short)act)camera_change_act((short)((short)act-camera_act));
#endif
    return 0;
}
