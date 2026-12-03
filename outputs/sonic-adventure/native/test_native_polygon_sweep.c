/* Fresh-process integration fixture using real world registration and triangles.
 * Static test records outlive all calls. Never invoked as production fallback. */
#include <ninja.h>
#include <string.h>
#include "collision/mesh.h"
#include "collision/polygon.h"
#include "collision/world.h"
#include "system/task.h"
#include "system/util.h"
#include "camera/camera.h"
#include "stage/stage.h"
extern Sint32 _stack_size_;
static NJS_MATRIX matrices[32];
static NJS_MODEL model;
static NJS_OBJECT object;
static struct polygon polygon;
static struct collision_mesh mesh;
static struct task owner;
static struct task_work owner_work;
static int checks;
static Float observed[12];
__declspec(dllexport) int jp_test_polygon_sweep_checks(void){return checks;}
__declspec(dllexport) void jp_test_polygon_sweep_observe(Float *out){memcpy(out,observed,sizeof observed);}
__declspec(dllexport) int jp_test_polygon_sweep(void)
{
    struct polygon_ball ball={0};NJS_POINT3 pos;NJS_VECTOR speed;int result,stack_level;
    const Float original_floor_y=0x1.fffffep-1f;
#define PCHECK(x) do{if(!(x))return __LINE__;checks++;}while(0)
    PCHECK(!collision_mesh_list && world_count==0);
    njInitMatrix(matrices,32,0);stack_level=_stack_size_;world_reset_gravity();debug_hidden=-1;
    object.model=&model;object.scl[0]=object.scl[1]=object.scl[2]=1;model.r=64;
    polygon.vertex[0]=(NJS_POINT3){-8,0,-8};polygon.vertex[1]=(NJS_POINT3){0,0,8};polygon.vertex[2]=(NJS_POINT3){8,0,-8};
    polygon.center=(NJS_POINT3){0,0,0};polygon.radius=256;
    mesh.object=&object;mesh.flags=WORLD_SOLID;mesh.polygons=mesh.last=&polygon;mesh.span=16;
    collision_mesh_list=&mesh;owner.work=&owner_work;world_add(WORLD_SOLID,&owner,&object);
    world_collect_all();PCHECK(world_count==1);
    ball.radius=1;ball.pos=(NJS_POINT3){0,3,0};ball.speed=(NJS_VECTOR){0,-4,0};ball.normal=(NJS_VECTOR){0,1,0};
    result=polygon_collect_near(&ball);PCHECK(result==1 && mesh.near_count==1 && mesh.near && mesh.near[0]==&polygon);
    result=polygon_sweep(&ball,&object,WORLD_SOLID);
    observed[0]=(Float)result;observed[1]=ball.hit.pos.y;observed[2]=ball.hit.speed.y;
    PCHECK(result && ball.count==1 && ball.hit_index==0);
    PCHECK(ball.hit.pos.y==original_floor_y && ball.hit.point.y==0 && ball.hit.speed.y==0);
    PCHECK(_stack_size_==stack_level);
    pos=(NJS_POINT3){0,3,0};speed=(NJS_VECTOR){0,-4,0};
    result=world_sweep_ball(&pos,&speed,NULL,0,1);
    observed[3]=(Float)result;observed[4]=pos.y;observed[5]=speed.y;
    PCHECK((result&HIT_GROUND)!=0 && pos.y==original_floor_y && speed.y==0);
    pos=(NJS_POINT3){0,3,0};speed=(NJS_VECTOR){0,-4,0};
    result=world_sweep_ball(&pos,&speed,NULL,WORLD_SOLID,1);
    PCHECK(result==0 && pos.y==3 && speed.y==-4);
    pos=(NJS_POINT3){0,3,0};speed=(NJS_VECTOR){0,-4,0};
    result=camera_sweep_hits(&pos,&speed,NULL,1);
    observed[6]=(Float)result;observed[7]=pos.y;PCHECK(result && pos.y==original_floor_y);
    pos=(NJS_POINT3){1000,3,0};speed=(NJS_VECTOR){0,-4,0};
    result=world_sweep_all_hit(&pos,&speed,NULL,1);
    PCHECK(!result && pos.x==1000 && pos.y==3 && speed.y==-4);
    ball.radius=0;PCHECK(!polygon_sweep(&ball,&object,WORLD_SOLID));
    PCHECK(_stack_size_==stack_level);
    return 0;
#undef PCHECK
}

/* Direct original polygon boundary; fresh-process tests own these records. */
__declspec(dllexport) int jp_test_polygon_record_case(const void *vertices,
    const void *input,unsigned attr,int copies,void *output,int *stack_after)
{
    static struct polygon triangles[16];
    static struct polygon *near_list[16];
    struct polygon_ball ball;
    int i,result;
    if (sizeof ball!=132 || copies<1 || copies>16) return -1;
    njInitMatrix(matrices,32,0);debug_hidden=-1;
    memset(&mesh,0,sizeof mesh);memset(triangles,0,sizeof triangles);
    for(i=0;i<copies;i++){
        memcpy(triangles[i].vertex,vertices,36);triangles[i].attr=attr;
        near_list[i]=&triangles[i];
    }
    mesh.object=&object;mesh.flags=WORLD_SOLID;mesh.near=near_list;mesh.near_count=copies;
    collision_mesh_list=&mesh;memcpy(&ball,input,132);
    result=polygon_sweep(&ball,&object,WORLD_SOLID);
    memcpy(output,&ball,132);*stack_after=_stack_size_;
    return result;
}

/* Ray queries use the actual world_add/collect/list lifecycle, not a stub. */
__declspec(dllexport) int jp_test_polygon_ray_case(const void *vertices,
    const void *input,unsigned attr,int copies,void *output,int *stack_after)
{
    static struct polygon triangles[2];static int registered;
    struct ray_query query;int i,result;
    if(sizeof query!=76 || copies<0 || copies>2)return -1;
    njInitMatrix(matrices,32,0);debug_hidden=-1;
    object.model=&model;object.scl[0]=object.scl[1]=object.scl[2]=1;model.r=64;
    owner.work=&owner_work;
    if(!registered){world_add(WORLD_SOLID,&owner,&object);registered=1;}
    memset(&mesh,0,sizeof mesh);memset(triangles,0,sizeof triangles);
    for(i=0;i<copies;i++){
        memcpy(triangles[i].vertex,(const char *)vertices+36*i,36);triangles[i].attr=attr;
        if(i)triangles[i].prev=&triangles[i-1];
        if(i+1<copies)triangles[i].next=&triangles[i+1];
    }
    mesh.object=&object;mesh.flags=WORLD_SOLID;
    mesh.polygons=copies?triangles:NULL;mesh.last=copies?&triangles[copies-1]:NULL;
    collision_mesh_list=&mesh;world_collect_all();memcpy(&query,input,76);
    result=polygon_cast_ray(&query);memcpy(output,&query,76);*stack_after=_stack_size_;
    return result;
}
