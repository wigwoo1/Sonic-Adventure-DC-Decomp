/* Value translation of njModelE.c's easy_calc_body SH-4 assembly. */
#include "jp_native_easy_projection.h"
#include "jp_native_sprite_numeric.h"
#include "../third_party/skmp-sh4-fpu/sh4_fpu_approx.h"
#include <string.h>
float *jp_ninja_current_matrix_storage(void);
_Static_assert(sizeof(struct jp_easy_calc_work)==80,"Easy native work layout");
static uint32_t easy_bits(float f){uint32_t u;memcpy(&u,&f,4);return u;}
static float easy_value(uint32_t u){float f;memcpy(&f,&u,4);return f;}
static int easy_projection_overlap(const void *a,size_t an,const void *b,size_t bn){
    uintptr_t x=(uintptr_t)a,y=(uintptr_t)b;
    if(an>UINTPTR_MAX-x || bn>UINTPTR_MAX-y)return 1;
    return x<y+bn && y<x+an;
}
int jp_easy_project(const struct jp_easy_calc_work *w,size_t output_bytes,
                    size_t point_span,size_t normal_span,Sint32 *behind){
    if(!w || !behind || w->point_count<0 || w->point_count>65536)return 1;
    size_t count=(size_t)w->point_count,bytes=count*16;
    if(easy_projection_overlap(behind,4,w,sizeof(*w)))return 1;
    if(count && (!w->queue_points || w->cache_points!=w->queue_points ||
       !w->points || !w->normals || ((uintptr_t)w->queue_points&3) ||
       bytes>output_bytes || count>point_span || count>normal_span))return 1;
    if(!count){*behind=0;return 0;}
    if(easy_projection_overlap(w->queue_points,bytes,w,sizeof(*w)) ||
       easy_projection_overlap(w->queue_points,bytes,w->points,count*12) ||
       easy_projection_overlap(w->queue_points,bytes,w->normals,count*12) ||
       easy_projection_overlap(w->queue_points,bytes,behind,4) ||
       easy_projection_overlap(behind,4,w->points,count*12) ||
       easy_projection_overlap(behind,4,w->normals,count*12))return 1;
    uint32_t matrix[16],light[4],lit[4];
    float *current=jp_ninja_current_matrix_storage();
    if(!current || easy_projection_overlap(w->queue_points,bytes,current,64) ||
       easy_projection_overlap(behind,4,current,64))return 1;
    memcpy(matrix,current,64);memcpy(light,&w->light_direction,12);light[3]=0;
    /* SZ=1 FMOV pairs in the assembly copy each back-bank matrix column
     * into an active FV register before FIPR transforms the light direction. */
    for(unsigned i=0;i<3;i++)
        lit[i]=easy_bits(jp_sprite_multiply(easy_value(sh4_fipr(light,matrix+i*4,1)),w->negative_diffuse));
    lit[3]=easy_bits(w->ambient);
    Sint32 rejected=0;
    for(size_t i=0;i<count;i++){
        uint32_t vertex[4],normal[4];
        memcpy(vertex,&w->points[i],12);vertex[3]=0x3f800000u;
        sh4_ftrv(matrix,vertex,1);
        memcpy(normal,&w->normals[i],12);normal[3]=0x3f800000u;
        float intensity=easy_value(sh4_fipr(lit,normal,1));
        if(!jp_sprite_gt(intensity,w->ambient))intensity=w->ambient;
        float x=easy_value(vertex[0]),y=easy_value(vertex[1]),z=easy_value(vertex[2]);
        float reciprocal=jp_sprite_divide(1.0f,z);
        if(!jp_sprite_gt(z,0.0f))rejected++;
        struct jp_easy_projected_point out;
        out.x=jp_sprite_add(jp_sprite_multiply(jp_sprite_multiply(w->projection_x,x),reciprocal),w->center_x);
        out.y=jp_sprite_add(jp_sprite_multiply(jp_sprite_multiply(w->projection_y,y),reciprocal),w->center_y);
        out.reciprocal_z=reciprocal;out.intensity=intensity;
        memcpy(w->queue_points+i,&out,16);
    }
    *behind=rejected;return 0;
}
