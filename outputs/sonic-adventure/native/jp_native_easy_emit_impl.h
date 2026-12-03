/* Included after the private adapted original Easy packet writers. */
#include "jp_native_easy_emit.h"
#include <string.h>
#include <limits.h>
_Static_assert(sizeof(struct projected_point)==16,"Easy projected record");
_Static_assert(sizeof(struct vertex_packet)==32,"Easy packet words");
static int easy_finite(float f,int nonzero){
    uint32_t word;memcpy(&word,&f,4);
    return (word&0x7f800000u)!=0x7f800000u && (!nonzero || (word&0x7fffffffu));
}
static int easy_overlap(const void *a,size_t an,const void *b,size_t bn){
    uintptr_t x=(uintptr_t)a,y=(uintptr_t)b;
    if(an>UINTPTR_MAX-x || bn>UINTPTR_MAX-y)return 1;
    return x<y+bn && y<x+an;
}
__declspec(dllexport) int jp_easy_emit_mesh(NJS_MESHSET *mesh,size_t indices,size_t uvs,
    const struct jp_easy_projected_point *points,size_t count,int textured,int near,
    const struct jp_easy_projection *projection,void *output,size_t capacity,size_t *written){
    size_t consumed=0,corners=0,bound=0;unsigned kind;
    if(!mesh || !points || !count || count>65536 || !projection || !output || !written ||
       ((uintptr_t)output&3) || !mesh->meshes || !mesh->nbMesh ||
       (textured!=0 && textured!=1) || (near!=0 && near!=1))return 100;
    if(indices>(1u<<20) || uvs>(1u<<20))return 100;
    kind=mesh->type_matId&NJD_MESHSET_MASK;
    if(kind!=NJD_MESHSET_3 && kind!=NJD_MESHSET_4 && kind!=NJD_MESHSET_TRIMESH)return 101;
    if(!easy_finite(projection->x,1) || !easy_finite(projection->y,1) ||
       !easy_finite(projection->center_x,0) || !easy_finite(projection->center_y,0))return 100;
    for(size_t i=0;i<count;i++){
        if(!easy_finite(points[i].x,0) || !easy_finite(points[i].y,0) ||
           !easy_finite(points[i].reciprocal_z,1) || !easy_finite(points[i].intensity,0))return 100;
    }
    for(unsigned i=0;i<mesh->nbMesh;i++){
        size_t n=kind==NJD_MESHSET_3?3:4;
        if(kind==NJD_MESHSET_TRIMESH){
            if(consumed>=indices)return 100;
            n=(uint16_t)mesh->meshes[consumed++]&0x7fff;
            if(n<3)return 100;
        }
        if(n>indices-consumed)return 100;
        for(size_t j=0;j<n;j++){
            int index=mesh->meshes[consumed+j];
            if(index<0 || (size_t)index>=count)return 100;
        }
        consumed+=n;corners+=n;
        bound+=kind==NJD_MESHSET_3?4:kind==NJD_MESHSET_4?12:(n-2)*4;
    }
    if(textured && (!mesh->vertuv || corners>uvs))return 100;
    if(bound>SIZE_MAX/32 || bound*32>capacity)return 102;
    size_t bytes=bound*32;
    if(easy_overlap(output,bytes,points,count*sizeof(*points)) ||
       easy_overlap(output,bytes,mesh,sizeof(*mesh)) ||
       easy_overlap(output,bytes,mesh->meshes,consumed*sizeof(Sint16)) ||
       easy_overlap(output,bytes,projection,sizeof(*projection)) ||
       easy_overlap(output,bytes,written,sizeof(*written)) ||
       (textured && easy_overlap(output,bytes,mesh->vertuv,corners*sizeof(NJS_COLOR))))return 100;
    NJS_VERTEX_BUF *saved=_nj_vertex_buf_;
    struct vertex_packet *saved_cursor=packet_cursor,*end;
    struct calc_work saved_calc=calc;
    _nj_vertex_buf_=(NJS_VERTEX_BUF *)(uintptr_t)points;packet_cursor=output;
    calc.projection_x=projection->x;calc.projection_y=projection->y;
    calc.center_x=projection->center_x;calc.center_y=projection->center_y;
    if(textured){
        if(kind==NJD_MESHSET_3)end=near?draw_tex_triangles_near(mesh):draw_tex_triangles(mesh);
        else if(kind==NJD_MESHSET_4)end=near?draw_tex_quads_near(mesh):draw_tex_quads(mesh);
        else end=near?draw_tex_strips_near(mesh):draw_tex_strips(mesh);
    }else{
        if(kind==NJD_MESHSET_3)end=near?draw_solid_triangles_near(mesh):draw_solid_triangles(mesh);
        else if(kind==NJD_MESHSET_4)end=near?draw_solid_quads_near(mesh):draw_solid_quads(mesh);
        else end=near?draw_solid_strips_near(mesh):draw_solid_strips(mesh);
    }
    _nj_vertex_buf_=saved;packet_cursor=saved_cursor;calc=saved_calc;
    *written=(size_t)((unsigned char *)end-(unsigned char *)output);
    return 0;
}
