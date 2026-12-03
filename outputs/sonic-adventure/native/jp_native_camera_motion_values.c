/* Authored native contracts for the pinned SDK's assembly camera services.
 * One shared matrix/stack/view owner; fixed RZ/DN1 value operations. Original
 * assembly stays external. These APIs require valid camera/stack/axis data. */
#include <ninja.h>
#include <stdint.h>
#include <string.h>
#include "jp_native_sprite_numeric.h"
#include "../third_party/skmp-sh4-fpu/sh4_fpu_approx.h"
uint32_t jp_rz_scalar32_add(uint32_t,uint32_t);
uint32_t jp_rz_scalar32_subtract(uint32_t,uint32_t);
uint32_t jp_rz_scalar32_multiply(uint32_t,uint32_t);
uint32_t jp_rz_scalar32_divide(uint32_t,uint32_t);
uint32_t jp_rz_scalar32_fmac(uint32_t,uint32_t,uint32_t);
uint32_t jp_rz_camera_acos(uint32_t);
uint32_t jp_rz_camera_sqrt(uint32_t);
int32_t jp_sdk_motion_to_int(float);
float *jp_ninja_current_matrix_storage(void);
extern NJS_MATRIX *_nj_base_matrix_ptr_;
extern int32_t _stack_size_;
extern NJS_VIEW *_nj_view_;
_Alignas(32) NJS_MATRIX _nj_camera_matrix_;
static uint32_t bits(float v){uint32_t w;memcpy(&w,&v,4);return w;}
static float number(uint32_t w){float v;memcpy(&v,&w,4);return v;}
static int32_t signed_word(uint32_t w){int32_t v;memcpy(&v,&w,4);return v;}
#define MUL jp_rz_scalar32_multiply
#define ADD jp_rz_scalar32_add
#define SUB jp_rz_scalar32_subtract
#define NEG(x) ((x)^UINT32_C(0x80000000))
#define ONE UINT32_C(0x3f800000)
static int negative(uint32_t w){return jp_sprite_lt(number(w),0.0f);}
static uint32_t angle(uint32_t radians)
{return (uint32_t)jp_sdk_motion_to_int(number(MUL(UINT32_C(0x4622f986),radians)))&65535u;}
static void transform_pair(uint32_t *m,int a,int b,const uint32_t *va,const uint32_t *vb)
{
    uint32_t first[4],second[4];memcpy(first,va,16);memcpy(second,vb,16);
    sh4_ftrv(m,first,1);sh4_ftrv(m,second,1);
    memcpy(m+a*4,first,16);memcpy(m+b*4,second,16);
}
static void memory_pair(uint32_t *m,int a,int b,uint32_t c,uint32_t s,int add_first)
{
    for(int i=0;i<4;i++){
        uint32_t x=m[a*4+i],y=m[b*4+i];
        uint32_t cx=MUL(c,x),sy=MUL(s,y),cy=MUL(c,y),sx=MUL(s,x);
        m[a*4+i]=add_first?ADD(sy,cx):SUB(cx,sy);
        m[b*4+i]=add_first?SUB(cy,sx):ADD(cy,sx);
    }
}
void njRotate(NJS_MATRIX *matrix,NJS_VECTOR *axis,Angle value)
{
    uint32_t x=bits(axis->x),y=bits(axis->y),z=bits(axis->z);
    uint32_t squared=jp_rz_scalar32_fmac(z,z,MUL(y,y));
    uint32_t sx,cx,sy,cy,s,c;
    if(jp_sprite_eq(number(z),0.0f)&&!jp_sprite_eq(number(y),0.0f)){sx=negative(y)?NEG(ONE):ONE;cx=0;}
    else if(jp_sprite_eq(number(y),0.0f)){sx=0;cx=negative(z)||jp_sprite_eq(number(z),0.0f)?NEG(ONE):ONE;}
    else {uint32_t inv=sh4_fsrra(squared,1);sx=MUL(y,inv);cx=MUL(z,inv);}
    uint32_t h=jp_rz_camera_sqrt(squared);
    if(jp_sprite_eq(number(h),0.0f)&&!jp_sprite_eq(number(x),0.0f)){sy=negative(x)?NEG(ONE):ONE;cy=0;}
    else if(jp_sprite_eq(number(x),0.0f)){sy=0;cy=negative(h)||jp_sprite_eq(number(h),0.0f)?NEG(ONE):ONE;}
    else {sy=x;cy=h;}
    uint32_t words[16];float *target=matrix?(float *)matrix:jp_ninja_current_matrix_storage();memcpy(words,target,64);
    sh4_fsca((uint32_t)value,1,&s,&c);
    if(matrix){
        memory_pair(words,1,2,cx,NEG(sx),1);
        memory_pair(words,0,2,cy,sy,0);
        memory_pair(words,0,1,c,s,1);
        memory_pair(words,0,2,cy,NEG(sy),0);
        memory_pair(words,1,2,cx,sx,1);
    }else{
        uint32_t a[4]={0,cx,NEG(sx),0},b[4]={0,sx,cx,0};transform_pair(words,1,2,a,b);
        uint32_t d[4]={cy,0,NEG(sy),0},e[4]={sy,0,cy,0};transform_pair(words,0,2,d,e);
        uint32_t f[4]={c,s,0,0},g[4]={NEG(s),c,0,0};transform_pair(words,0,1,f,g);
        uint32_t j[4]={cy,0,sy,0},k[4]={NEG(sy),0,cy,0};transform_pair(words,0,2,j,k);
        uint32_t l[4]={0,cx,sx,0},n[4]={0,NEG(sx),cx,0};transform_pair(words,1,2,l,n);
    }
    memcpy(target,words,64);
}
void njTranslateViewAbsolute(NJS_VIEW *v,Float x,Float y,Float z)
{
    if(!v)v=_nj_view_;
    uint32_t px=ADD(bits(x),bits(v->apx)),py=ADD(bits(y),bits(v->apy)),pz=ADD(bits(z),bits(v->apz));
    v->pz=number(pz);v->py=number(py);v->px=number(px);
}
void njSetCameraAngle(NJS_CAMERA *c,Angle a){c->ang=a;}
void njPointCameraInterest(NJS_CAMERA *c,Float px,Float py,Float pz)
{
    uint32_t v[4]={SUB(bits(px),bits(c->px)),SUB(bits(py),bits(c->py)),SUB(bits(pz),bits(c->pz)),0};
    uint32_t inv=sh4_fsrra(sh4_fipr(v,v,1),1);
    uint32_t x=MUL(v[0],inv),y=MUL(v[1],inv),z=MUL(v[2],inv);
    c->vx=number(x);c->vy=number(y);c->vz=number(z);memcpy(_nj_camera_matrix_,_unit_matrix_,64);
    uint32_t h2=jp_rz_scalar32_fmac(z,z,MUL(x,x));
    uint32_t yaw=angle(jp_rz_camera_acos(MUL(z,sh4_fsrra(h2,1))));
    njRotateY(&_nj_camera_matrix_,signed_word(negative(x)?0u-yaw:yaw));
    uint32_t h=jp_rz_camera_sqrt(h2),length2=jp_rz_scalar32_fmac(h,h,MUL(y,y));
    uint32_t pitch=angle(jp_rz_camera_acos(MUL(h,sh4_fsrra(length2,1))));
    njRotateX(&_nj_camera_matrix_,signed_word(negative(y)?pitch:0u-pitch));
    njRotateZ(&_nj_camera_matrix_,c->roll);
    NJS_VECTOR left={-1.0f,0.0f,0.0f},up={0.0f,1.0f,0.0f};
    njCalcVector(&_nj_camera_matrix_,&left,&c->lx);njUnitVector(&c->lx);
    njCalcVector(&_nj_camera_matrix_,&up,&c->ly);njUnitVector(&c->ly);
}
void njRollCameraInterest(NJS_CAMERA *c,Angle a)
{
    c->roll=signed_word((uint32_t)c->roll+(uint32_t)a);njUnitMatrix(&_nj_camera_matrix_);
    NJS_VECTOR direction={c->vx,c->vy,c->vz};njRotate(&_nj_camera_matrix_,&direction,a);
    NJS_VECTOR old=c->lx;njCalcVector(&_nj_camera_matrix_,&old,&c->lx);njUnitVector(&c->lx);
    old=c->ly;njCalcVector(&_nj_camera_matrix_,&old,&c->ly);njUnitVector(&c->ly);
}
void njSetCamera(NJS_CAMERA *c)
{
    memcpy(_nj_camera_matrix_,_unit_matrix_,64);njRotateZ(&_nj_camera_matrix_,signed_word(0u-(uint32_t)c->roll));
    uint32_t x=bits(c->vx),y=bits(c->vy),z=bits(c->vz);
    uint32_t h2=jp_rz_scalar32_fmac(z,z,MUL(x,x)),h=jp_rz_camera_sqrt(h2);
    uint32_t pitch=angle(jp_rz_camera_acos(MUL(h,sh4_fsrra(jp_rz_scalar32_fmac(h,h,MUL(y,y)),1))));
    njRotateX(&_nj_camera_matrix_,signed_word(negative(y)?0u-pitch:pitch));
    uint32_t yaw=angle(jp_rz_camera_acos(MUL(z,sh4_fsrra(h2,1))));
    njRotateY(&_nj_camera_matrix_,signed_word(negative(x)?yaw:0u-yaw));
    njTranslate(&_nj_camera_matrix_,number(NEG(bits(c->px))),number(NEG(bits(c->py))),number(NEG(bits(c->pz))));
    NJS_MATRIX *base=_nj_base_matrix_ptr_;njSetMatrix(NULL,base);_stack_size_=1;_nj_current_matrix_ptr_=base;
    memcpy(base,_unit_matrix_,64);njScale(base,-1.0f,-1.0f,1.0f);njMultiMatrix(base,&_nj_camera_matrix_);
    memcpy(_nj_view_matrix_,base,64);njSetMatrix(NULL,base);
    /* The division by aspect precedes division by twice the tangent. */
    Float t=njTan(signed_word(((uint32_t)c->ang>>1)|((uint32_t)c->ang&UINT32_C(0x80000000))));
    _nj_screen_.dist=jp_sprite_divide(jp_sprite_divide(_nj_screen_.w,_nj_scr_aspect_x_),jp_sprite_add(t,t));
    _nj_near_clip_=number(NEG(bits(c->n_clip)));_nj_far_clip_=number(NEG(bits(c->f_clip)));
}
