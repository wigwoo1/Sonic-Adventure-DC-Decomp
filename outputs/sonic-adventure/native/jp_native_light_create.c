/* Authored typed native contract of the pinned SDK's assembly creator.
 * Existing Ninja control/material owners and exact RZ/DN1 value services are
 * reused. Light records remain borrowed until deletion or system reset. */
#include <ninja.h>
#include <stdint.h>
#include <string.h>
#include "../third_party/skmp-sh4-fpu/sh4_fpu_approx.h"
uint32_t jp_rz_scalar32_multiply(uint32_t,uint32_t);
uint32_t jp_rz_scalar32_subtract(uint32_t,uint32_t);
uint32_t jp_rz_scalar32_divide(uint32_t,uint32_t);
uint32_t jp_rz_camera_sqrt(uint32_t);
int32_t jp_sdk_motion_to_int(float);
static uint32_t bits(float v){uint32_t w;memcpy(&w,&v,4);return w;}
static float number(uint32_t w){float v;memcpy(&v,&w,4);return v;}
#define MUL jp_rz_scalar32_multiply
#define SUB jp_rz_scalar32_subtract
#define DIV jp_rz_scalar32_divide
#define ONE UINT32_C(0x3f800000)
static uint32_t power_step(uint32_t value,int32_t step)
{
    if((uint32_t)step>=17u)step=16;
    if(!step)return ONE;
    if(step==1)return jp_rz_camera_sqrt(value);
    if(step==3)return MUL(value,jp_rz_camera_sqrt(value));
    if(step&1){for(int i=0;i<(step-5)/2;i++)value=MUL(value,value);return MUL(MUL(value,value),value);}
    for(int i=0;i<step/2-1;i++)value=MUL(value,value);
    return value;
}
static void scale_color(NJS_ARGB *out,const NJS_ARGB *in,uint32_t scale)
{
    uint32_t a=MUL(bits(in->a),scale),r=MUL(bits(in->r),scale),g=MUL(bits(in->g),scale),b=MUL(bits(in->b),scale);
    out->a=number(a);out->r=number(r);out->g=number(g);out->b=number(b);
}
void njCreateLight(NJS_LIGHT *light,Int type)
{
    int count=_nj_light_control_.count;
    /* The initialized SDK invariant is 0..32. Reject corrupt negative state
     * before a native write outside the shared control array. */
    if(count<0||count>=NJD_LIGHT_MAX)return;
    _nj_light_control_.light[count]=light;_nj_light_control_.count=count+1;
    light->stat=1;light->pnt=(NJS_POINT3){0,0,0};light->vctr=(NJS_VECTOR){0,0,-1};
    light->attr.lsrc=type;light->attr.iamb=number(0x3e4cccccu);light->attr.idif=1;light->attr.ispc=number(0x3e999999u);
    light->attr.nrang=1;light->attr.frang=number(0x477fff00u);light->attr.iang=0x071c;light->attr.oang=0x1555;
    light->attr.argb=(NJS_ARGB){0,1,1,1};
    light->ltcal.lpnt=(NJS_POINT3){0,0,0};light->ltcal.lvctr=(NJS_VECTOR){0,0,-1};
    light->ltcal.nrr=number(MUL(bits(light->attr.nrang),bits(light->attr.nrang)));
    light->ltcal.frr=number(MUL(bits(light->attr.frang),bits(light->attr.frang)));
    uint32_t sine,cosine;
    sh4_fsca(0x071cu,1,&sine,&cosine);uint32_t inner=MUL(cosine,cosine);light->ltcal.cosi=number(inner);
    sh4_fsca(0x1555u,1,&sine,&cosine);uint32_t outer=MUL(cosine,cosine);light->ltcal.cose=number(outer);
    uint32_t inverse=DIV(ONE,SUB(bits(light->attr.nrang),bits(light->attr.frang))^0x80000000u);
    light->ltcal.idev=number(inverse);light->ltcal.odev=number(MUL(bits(light->attr.frang),inverse));
    light->ltcal.reserve=0x071c1555;light->ltcal.exp=jp_sdk_motion_to_int(_nj_light_material_.exponent);light->ltcal.intns=1;
    uint32_t rate=type==0x88||type==0xc8?SUB(inner,outer):power_step(inner,light->ltcal.exp);
    light->ltcal.rate=number(sh4_fsrra(MUL(rate,rate),1));
    scale_color(&light->ltcal.atten,&light->attr.argb,ONE);
    scale_color(&light->ltcal.amb,&light->ltcal.atten,bits(light->attr.iamb));
    scale_color(&light->ltcal.dif,&light->ltcal.atten,bits(light->attr.idif));
    scale_color(&light->ltcal.spc,&light->ltcal.atten,bits(light->attr.ispc));
    njUnitMatrix(&light->mtrx);
}
__declspec(dllexport) uint32_t jp_test_light_power_word(uint32_t value,int32_t step){return power_step(value,step);}
