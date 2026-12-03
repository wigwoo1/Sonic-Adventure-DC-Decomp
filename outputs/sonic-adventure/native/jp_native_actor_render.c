#include "jp_native_actor_render.h"
#include "jp_model_preflight.h"
#include "jp_native_frames.h"
#include "jp_native_textures.h"
#include "jp_native_queue.h"
#define JP_MOTION_API
#include "jp_native_motion_store.h"
#include "system/task.h"
struct owner_record {const char *name;void *data;size_t bytes;uint32_t address,original_bytes,kind,original_element,element;};
_Static_assert(sizeof(struct owner_record)==48,"compiled model owner ABI");
unsigned jp_motion_models_count(void);
int jp_motion_models_entry(unsigned,struct owner_record *);
void jp_actor_original_step(struct task *);
void jp_model_raw_draw(NJS_MODEL *);
void jp_model_raw_nested(NJS_MODEL *);
void jp_model_raw_unculled(NJS_MODEL *);
int jp_actor_model_skip(int);
struct region {uintptr_t base;size_t bytes,element;uint32_t kind;};
enum {REGION_DATA=0,REGION_MODEL=2,REGION_MESH=3,MAX_REGIONS=8192,MAX_MESHES=4096};
static struct region regions[MAX_REGIONS];
static size_t region_count;
static uint64_t generation;
static struct jp_mesh_span spans[MAX_MESHES];
static uint32_t textures[MAX_MESHES];
static struct jp_actor_render_info info;
static int drawing;
static int fail(int error){if(!info.status)info.status=(uint32_t)error;return error;}
int jp_actor_render_status(void){return (int)info.status;}
void jp_actor_render_clear_error(void){if(!drawing)info.status=0;}
int jp_actor_render_snapshot(struct jp_actor_render_info *out){if(!out)return 100;*out=info;return 0;}
int jp_actor_render_scope_begin(void){if(drawing || info.scopes>=128)return fail(104);++info.scopes;return 0;}
int jp_actor_render_scope_end(void){if(!info.scopes || drawing)return fail(104);--info.scopes;return (int)info.status;}
void event_actor_step(struct task *task){
    if(jp_actor_render_scope_begin())return;
    jp_actor_original_step(task);(void)jp_actor_render_scope_end();
}
static void sort_regions(void){
    for(size_t gap=region_count/2;gap;gap/=2){
        for(size_t i=gap;i<region_count;i++){
            struct region value=regions[i];size_t at=i;
            while(at>=gap && regions[at-gap].base>value.base){regions[at]=regions[at-gap];at-=gap;}
            regions[at]=value;
        }
    }
}
static int catalog(void){
    struct jp_motion_info owner;
    if(jp_motions_snapshot(&owner) || owner.phase!=1 || !(owner.ready_mask&(1u<<JP_MOTION_MODELS)))return 104;
    if(generation==owner.generation && region_count)return 0;
    region_count=0;unsigned count=jp_motion_models_count();
    if(!count || count>MAX_REGIONS)return 100;
    for(unsigned i=0;i<count;i++){
        struct owner_record record;
        if(jp_motion_models_entry(i,&record))return 104;
        if(record.kind!=REGION_DATA && record.kind!=REGION_MODEL && record.kind!=REGION_MESH)continue;
        uintptr_t base=(uintptr_t)record.data;
        if(!base || !record.bytes || !record.element || record.bytes%record.element || record.bytes>UINTPTR_MAX-base ||
           (record.kind==REGION_MODEL && record.element!=sizeof(NJS_MODEL)) ||
           (record.kind==REGION_MESH && record.element!=sizeof(NJS_MESHSET)))return 100;
        regions[region_count++]=(struct region){base,record.bytes,record.element,record.kind};
    }
    if(!region_count)return 104;
    sort_regions();
    size_t used=0;uintptr_t end=0;
    for(size_t i=0;i<region_count;i++){
        struct region region=regions[i];
        if(region.base<end){
            struct region *previous=regions+used-1;
            if(region.base!=previous->base || region.bytes!=previous->bytes || region.element!=previous->element || region.kind!=previous->kind){region_count=0;return 100;}
            continue;
        }
        regions[used++]=region;end=region.base+region.bytes;
    }
    region_count=used;generation=owner.generation;info.regions=(uint32_t)used;++info.catalog_rebuilds;return 0;
}
static size_t extent(const void *pointer,size_t size,size_t alignment,uint32_t kind){
    uintptr_t address=(uintptr_t)pointer;if(!address || address%alignment)return 0;
    size_t lo=0,hi=region_count;
    while(lo<hi){size_t mid=lo+(hi-lo)/2;if(regions[mid].base<=address)lo=mid+1;else hi=mid;}
    if(!lo)return 0;
    const struct region *region=regions+lo-1;size_t offset=address-region->base;
    if(offset>=region->bytes || offset%size || region->kind!=kind ||
       (region->element!=size && !(kind==REGION_DATA && region->element==1)))return 0;
    return (region->bytes-offset)/size;
}
#define EXTENT(p,T,kind) extent(p,sizeof(T),_Alignof(T),kind)
static int prepare(NJS_MODEL *model){
    int result=catalog();if(result)return result;
    if(!EXTENT(model,NJS_MODEL,REGION_MODEL))return 103;
    size_t points=EXTENT(model->points,NJS_POINT3,REGION_DATA),normals=EXTENT(model->normals,NJS_VECTOR,REGION_DATA);
    size_t meshes=EXTENT(model->meshsets,NJS_MESHSET,REGION_MESH),materials=EXTENT(model->mats,NJS_MATERIAL,REGION_DATA);
    if(!points || !normals || !materials || !model->nbMeshset || model->nbMeshset>MAX_MESHES || model->nbMeshset>meshes || model->nbMat>materials)return 103;
    for(unsigned i=0;i<model->nbMeshset;i++){
        NJS_MESHSET *mesh=model->meshsets+i;
        spans[i].indices=EXTENT(mesh->meshes,Sint16,REGION_DATA);
        spans[i].uvs=mesh->vertuv?EXTENT(mesh->vertuv,NJS_COLOR,REGION_DATA):0;
        if(!spans[i].indices || (mesh->vertuv && !spans[i].uvs))return 103;
    }
    struct jp_model_bound bound;
    result=jp_model_preflight(model,points,normals,meshes,materials,spans,&bound);if(result)return 200+result;
    unsigned count=0;
    for(unsigned i=0;i<model->nbMeshset;i++){
        NJS_MATERIAL *material=model->mats+(model->meshsets[i].type_matId&0x3fff);Uint32 flags=material->attrflags;
        if(_nj_control_3d_flag_&NJD_CONTROL_3D_CONSTANT_ATTR)flags=(flags&_nj_constant_attr_and_)|_nj_constant_attr_or_;
        if(flags&NJD_FLAG_USE_TEXTURE){
            const NJS_TEXMEMLIST *texture=jp_renderer_texture_lookup(_nj_current_texlist,material->attr_texId&0x3fffffff);
            if(!texture)return 103;textures[count++]=texture->texparambuffer&0x1fffff;
        }
    }
    result=jp_model_reserve(&bound);if(result)return 300+result;
    result=jp_frames_prepare_textures(textures,count);if(result)return 400+result;
    return 0;
}
static void dispatch(NJS_MODEL *model,int mode){
    void (*raw)(NJS_MODEL *)=mode==0?jp_model_raw_draw:mode==1?jp_model_raw_nested:jp_model_raw_unculled;
    if(!info.scopes){raw(model);return;}
    ++info.calls;
    if(jp_actor_model_skip(mode==2)){++info.skipped;return;}
    if(info.status)return;
    if(drawing){++info.rejected;fail(104);return;}
    drawing=1;int result=prepare(model);
    if(!result){++info.raw_calls;raw(model);if(jp_queue_status())result=300+jp_queue_status();else if(jp_frames_status())result=400+jp_frames_status();}
    if(result){++info.rejected;fail(result);}
    drawing=0;
}
void draw_model(NJS_MODEL *model){dispatch(model,0);}
void draw_model_nested(NJS_MODEL *model){dispatch(model,1);}
void draw_model_unculled(NJS_MODEL *model){dispatch(model,2);}
