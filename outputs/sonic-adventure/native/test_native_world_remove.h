/* Private fixture boundaries in the one original world translation unit.
 * No production callbacks are replaced; borrowed inputs outlive every call. */
#include <stddef.h>
__declspec(dllexport) void jp_test_world_remove_layout(unsigned *out)
{
    out[0]=ADDED;out[1]=sizeof(struct world_object);
    out[2]=offsetof(struct world_object,object);out[3]=offsetof(struct world_object,owner);
    out[4]=sizeof(struct collision_mesh);out[5]=offsetof(struct collision_mesh,object);
}
__declspec(dllexport) int jp_test_world_remove_seed(const void *entries,int count,struct collision_mesh *meshes)
{
    if(!entries || count<0 || count>ADDED)return -1;
    memcpy(world_added,entries,sizeof world_added);world_added_count=(Sint16)count;
    collision_mesh_list=meshes;return 0;
}
__declspec(dllexport) int jp_test_world_remove_observe(void *entries)
{
    if(entries)memcpy(entries,world_added,sizeof world_added);
    return world_added_count;
}
__declspec(dllexport) const struct collision_mesh *jp_test_world_remove_mesh_head(void)
{return collision_mesh_list;}
