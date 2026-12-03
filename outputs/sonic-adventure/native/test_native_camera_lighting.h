/* Private fixture accessors in the original camera/light translation unit.
 * Seeding is test data, not production light initialization. */
#include <stddef.h>
struct jp_light_saved {struct sources_file file;NJS_VECTOR world,down;NJS_LIGHT main;};
__declspec(dllexport) unsigned jp_test_camera_light_bytes(void){return sizeof(struct jp_light_saved);}
__declspec(dllexport) void jp_test_camera_light_save(void *out)
{
    struct jp_light_saved value;memset(&value,0,sizeof value);value.file=sources_file;
    value.world=light_world_dir;value.down=light_down;value.main=light_main;memcpy(out,&value,sizeof value);
}
__declspec(dllexport) void jp_test_camera_light_restore(const void *in)
{
    struct jp_light_saved value;memcpy(&value,in,sizeof value);sources_file=value.file;
    light_world_dir=value.world;light_down=value.down;light_main=value.main;
}
__declspec(dllexport) void jp_test_camera_light_seed(int ry,int rz,const Float *v)
{
    sources_file.light_ry=ry;sources_file.light_rz=rz;sources_file.light_specular=v[0];sources_file.light_diffuse=v[1];sources_file.light_ambient=v[2];
    sources_file.light_r=v[3];sources_file.light_g=v[4];sources_file.light_b=v[5];light_down=(NJS_VECTOR){0,-1,0};
    memset(&light_main,0,sizeof light_main);light_main.ltcal.intns=1;light_main.attr.argb.a=1;
}
__declspec(dllexport) void jp_test_camera_light_data(NJS_LIGHT *out,NJS_VECTOR *world)
{memcpy(out,&light_main,sizeof light_main);*world=light_world_dir;}
__declspec(dllexport) void jp_test_camera_light_layout(unsigned *out)
{
    out[0]=sizeof(NJS_LIGHT);out[1]=offsetof(NJS_LIGHT,attr);out[2]=offsetof(NJS_LIGHT_ATTR,func);
    out[3]=offsetof(NJS_LIGHT_ATTR,iang);out[4]=sizeof(struct sources_file);out[5]=offsetof(struct sources_file,dat_8c6b9168);
}
__declspec(dllexport) void jp_test_camera_view_work(const Float *pos,const Angle *ang,const Float *offset)
{
    struct task_work work;memset(&work,0,sizeof work);memcpy(&work.pos,pos,12);memcpy(&work.ang,ang,12);
    memcpy(&camera_control_record.offset,offset,12);camera_apply_view(&work);
}
__declspec(dllexport) void jp_test_camera_view_offset(Float *out){memcpy(out,&camera_control_record.offset,12);}
