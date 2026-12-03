#include <string.h>
#include "collision/mesh.h"
#include "collision/polygon.h"
#define CHECK(x) do { if (!(x)) { result=__LINE__; goto done; } checks++; } while(0)
#define CLOSE(x,y) ((x)-(y)<0.00001f && (y)-(x)<0.00001f)
static int checks;
__declspec(dllexport) int jp_test_mesh_heights_checks(void) { return checks; }
__declspec(dllexport) int jp_test_mesh_heights(void) {
    struct collision_mesh mesh={0}, other={0}, *saved=collision_mesh_list;
    struct polygon p[3]={0}; struct height_query q; NJS_OBJECT object={0}, missing={0};
    int result=0, i; checks=0;
    mesh.object=&object; mesh.flags=0x1357; mesh.polygons=p; mesh.last=p+2; mesh.span=20;
    for (i=0;i<3;i++) {
        p[i].vertex[0]=(NJS_POINT3){-10,(float)(i*4),-10};
        p[i].vertex[1]=(NJS_POINT3){0,(float)(i*4),10};
        p[i].vertex[2]=(NJS_POINT3){10,(float)(i*4),-10};
        p[i].center=(NJS_POINT3){0,(float)(i*4),0}; p[i].radius=200;
        p[i].prev=i?p+i-1:0; p[i].next=i<2?p+i+1:0;
    }
    collision_mesh_list=&other; other.object=&missing; other.next=&mesh;
    memset(&q,0,sizeof(q)); q.pos.y=6;
    CHECK(polygon_find_heights(&q,&object,0xffff));
    CHECK(q.below.found && q.below.level==4 && q.above.found && q.above.level==8);
    CHECK(q.below.flags==mesh.flags && q.above.flags==mesh.flags);
    CHECK(q.below.normal.x==0 && q.below.normal.y==1 && q.below.normal.z==0);
    CHECK(q.below.ang_x==0 && q.below.ang_z==0);
    q.pos.y=4; CHECK(polygon_find_heights(&q,&object,0));
    CHECK(q.below.level==4 && q.above.level==8);
    q.pos.y=20; CHECK(polygon_find_heights(&q,&object,0));
    CHECK(q.below.level==8 && !q.above.found && q.above.level==240);
    q.pos.y=-2; CHECK(polygon_find_heights(&q,&object,0));
    CHECK(!q.below.found && q.below.level==-222 && q.above.level==0);
    q.pos=(NJS_POINT3){10,6,-10}; CHECK(!polygon_find_heights(&q,&object,0));
    CHECK(!q.below.found && !q.above.found); /* A vertex is excluded. */
    collision_mesh_list=0; q.below.level=123; q.above.level=456;
    CHECK(!polygon_find_heights(&q,&object,0));
    CHECK(q.below.level==123 && q.above.level==456);
    collision_mesh_list=&mesh;
    q.pos=(NJS_POINT3){0,6,0}; mesh.span=0;
    CHECK(!polygon_find_heights(&q,&object,0)); /* Forward upper bound strict. */
    mesh.span=20;
    for(i=0;i<3;i++) p[i].vertex[1]=p[i].vertex[0];
    CHECK(!polygon_find_heights(&q,&object,0)); /* Degenerate triangles. */
    /* Independent planes y=x and y=z have known heights and unit normals. */
    mesh.polygons=mesh.last=p; p[0].next=p[0].prev=0; mesh.span=40;
    p[0].center=(NJS_POINT3){0,0,0}; p[0].radius=1000;
    p[0].vertex[0]=(NJS_POINT3){-10,-10,-10};
    p[0].vertex[1]=(NJS_POINT3){0,0,10};
    p[0].vertex[2]=(NJS_POINT3){10,10,-10};
    q.pos=(NJS_POINT3){2,6,0};
    CHECK(polygon_find_heights(&q,&object,0));
    CHECK(CLOSE(q.below.level,2));
    CHECK(CLOSE(q.below.normal.x,-0.70710678f) && CLOSE(q.below.normal.y,0.70710678f));
    CHECK(q.below.ang_x==0 && q.below.ang_z==8191);
    for(i=0;i<3;i++) p[0].vertex[i].y=p[0].vertex[i].z;
    q.pos=(NJS_POINT3){0,6,2};
    CHECK(polygon_find_heights(&q,&object,0));
    CHECK(CLOSE(q.below.level,2) && CLOSE(q.below.normal.z,-0.70710678f));
    CHECK(q.below.ang_x==-8191 && q.below.ang_z==0);
    { NJS_POINT3 swap=p[0].vertex[1];p[0].vertex[1]=p[0].vertex[2];p[0].vertex[2]=swap; }
    CHECK(polygon_find_heights(&q,&object,0));
    CHECK(CLOSE(q.below.level,2) && CLOSE(q.below.normal.y,-0.70710678f));
    /* Three z-sorted triangles straddle the search window. */
    mesh.polygons=p;mesh.last=p+2;mesh.span=1;
    for(i=0;i<3;i++) {
        float z=(float)(i*10-10), y=(float)(i*4);
        p[i].vertex[0]=(NJS_POINT3){-30,y,z-20};
        p[i].vertex[1]=(NJS_POINT3){0,y,z+40};
        p[i].vertex[2]=(NJS_POINT3){30,y,z-20};
        p[i].center=(NJS_POINT3){0,y,z};p[i].radius=2500;
        p[i].next=i<2?p+i+1:0;p[i].prev=i?p+i-1:0;
    }
    q.pos=(NJS_POINT3){0,12,0};
    CHECK(polygon_find_heights(&q,&object,0));
    CHECK(q.below.level==4); /* Forward skip finds only middle. */
    q.pos.z=11;
    CHECK(polygon_find_heights(&q,&object,0));
    CHECK(q.below.level==8); /* Backward includes lower-bound equality. */
    q.pos.z=-1;
    CHECK(!polygon_find_heights(&q,&object,0)); /* Forward excludes upper equality. */
    /* The radius filter includes equality and excludes a point just beyond. */
    mesh.polygons=mesh.last=p+1;p[1].next=p[1].prev=0;mesh.span=40;
    p[1].radius=0;q.pos=(NJS_POINT3){0,34,0};
    CHECK(polygon_find_heights(&q,&object,0)); /* dy=30, radius+margin=900. */
    q.pos.y=34.01f;
    CHECK(!polygon_find_heights(&q,&object,0));
    /* First matching mesh wins, even if another has a valid surface. */
    other.object=&object;other.polygons=0;other.next=&mesh;collision_mesh_list=&other;
    q.pos.y=10;CHECK(!polygon_find_heights(&q,&object,0));
done: collision_mesh_list=saved; return result;
}
