/* Bridge the original pointer-only SDK entry to caller-owned model extents. */
#include "jp_native_simple_sdk.h"
#include "jp_native_frames_internal.h"
#include "jp_native_queue_intensity.h"

int jp_simple_draw_model_bounded(NJS_MODEL *,size_t,size_t,size_t,
                                const struct simple_mesh_span *,size_t,int32_t *);

/* One game thread owns the scope. The caller keeps descriptors and model
 * storage alive for the full traversal, including its motion callbacks. */
static const struct simple_model_span *registered_models;
static size_t registered_count;
static const struct jp_simple_asset_region *catalog;
static size_t catalog_count;
static struct simple_mesh_span *catalog_spans;
static size_t catalog_span_count;
static int first_error;

static int region_end(const struct jp_simple_asset_region *region,uintptr_t *end)
{
    uintptr_t base=(uintptr_t)region->base;
    if(!base || !region->bytes || !region->element || region->bytes%region->element ||
       region->bytes>UINTPTR_MAX-base)return 0;
    switch(region->kind){
    case JP_SIMPLE_ASSET_DATA: break;
    case JP_SIMPLE_ASSET_MODEL: if(region->element!=sizeof(NJS_MODEL))return 0;break;
    case JP_SIMPLE_ASSET_MESHSET: if(region->element!=sizeof(NJS_MESHSET))return 0;break;
    default: return 0;
    }
    *end=base+region->bytes;
    return 1;
}

static void sort_regions(struct jp_simple_asset_region *regions,size_t count)
{
    for(size_t gap=count/2;gap;gap/=2){
        for(size_t i=gap;i<count;i++){
            struct jp_simple_asset_region region=regions[i];
            size_t at=i;
            while(at>=gap && (uintptr_t)regions[at-gap].base>(uintptr_t)region.base){
                regions[at]=regions[at-gap];
                at-=gap;
            }
            regions[at]=region;
        }
    }
}

int jp_simple_model_catalog_read(jp_simple_owner_reader read,unsigned count,
                                 struct jp_simple_asset_region *regions,size_t capacity,size_t *written)
{
    if(!read || !count || !regions || !capacity || !written)return 100;
    size_t used=0;
    for(unsigned i=0;i<count;i++){
        struct jp_simple_owner_record record={0};
        if(read(i,&record))return 104;
        enum jp_simple_asset_kind kind;
        /* Model-owner kind IDs come from its native layout table. */
        switch(record.kind){
        case 0: kind=JP_SIMPLE_ASSET_DATA;break;
        case 2: kind=JP_SIMPLE_ASSET_MODEL;break;
        case 3: kind=JP_SIMPLE_ASSET_MESHSET;break;
        default: continue;
        }
        struct jp_simple_asset_region region={record.data,record.host_bytes,record.host_element,kind};
        uintptr_t end;
        if(used==capacity || !region_end(&region,&end))return 100;
        regions[used++]=region;
    }
    if(!used)return 104;
    sort_regions(regions,used);
    size_t distinct=0;
    uintptr_t previous_end=0;
    for(size_t i=0;i<used;i++){
        const struct jp_simple_asset_region region=regions[i];
        uintptr_t base=(uintptr_t)region.base;
        if(base<previous_end){
            const struct jp_simple_asset_region *prior=regions+distinct-1;
            if(region.base!=prior->base || region.bytes!=prior->bytes ||
               region.element!=prior->element || region.kind!=prior->kind)return 100;
            continue;
        }
        previous_end=base+region.bytes;
        regions[distinct++]=region;
    }
    *written=distinct;
    return 0;
}

int jp_simple_model_scope_begin(const struct simple_model_span *entries,size_t count)
{
    if(registered_models || catalog || !entries || !count || count>65535)return 103;
    for(size_t i=0;i<count;i++){
        if(!entries[i].model || !entries[i].spans || !entries[i].meshsets ||
           !entries[i].points || !entries[i].materials)return 100;
    }
    registered_models=entries;
    registered_count=count;
    first_error=0;
    return 0;
}

int jp_simple_model_scope_begin_catalog(const struct jp_simple_asset_region *regions,size_t count,
                                        struct simple_mesh_span *scratch,size_t capacity)
{
    if(registered_models || catalog || !regions || !count || !scratch || !capacity)return 103;
    uintptr_t previous_end=0;
    for(size_t i=0;i<count;i++){
        const struct jp_simple_asset_region *region=regions+i;
        if((uintptr_t)region->base<previous_end || !region_end(region,&previous_end))return 100;
    }
    catalog=regions;
    catalog_count=count;
    catalog_spans=scratch;
    catalog_span_count=capacity;
    first_error=0;
    return 0;
}

int jp_simple_model_scope_end(void)
{
    if(!registered_models && !catalog)return 103;
    registered_models=NULL;
    registered_count=0;
    catalog=NULL;
    catalog_count=0;
    catalog_spans=NULL;
    catalog_span_count=0;
    return first_error;
}

int jp_simple_model_scope_status(void)
{
    return first_error;
}

static int abandon_recording(int status)
{
    if(jp_queue_status()==JP_QUEUE_GUARD || jp_frames_status()==JP_FRAME_GUARD)return 105;
    jp_queue_clear_error();
    if(!jp_frame_queue_idle() && jp_queue_discard_active())return 105;
    if(jp_queue_reset_frame())return 105;
    jp_frames_clear_error();
    return status;
}

int jp_simple_model_catalog_capture(const struct jp_simple_asset_region *regions,size_t count,
    struct simple_mesh_span *scratch,size_t capacity,jp_simple_catalog_draw draw,void *context,uint64_t *out)
{
    if(!draw || !out)return 100;
    if(jp_queue_status()!=JP_QUEUE_OK || jp_frames_status()!=JP_FRAME_OK || !jp_frame_queue_empty())return 103;
    int status=jp_simple_model_scope_begin_catalog(regions,count,scratch,capacity);
    if(status)return status;
    int callback_status=draw(context);
    status=jp_simple_model_scope_end();
    if(!status)status=callback_status;
    if(status)return abandon_recording(status);
    uint64_t frame=0;
    status=jp_frames_submit(&frame);
    if(status)return abandon_recording(status);
    *out=frame;
    return 0;
}

static size_t extent(const void *pointer,size_t element,size_t alignment,enum jp_simple_asset_kind kind)
{
    uintptr_t address=(uintptr_t)pointer;
    if(!address || address%alignment)return 0;
    size_t first=0,last=catalog_count;
    while(first<last){
        size_t middle=first+(last-first)/2;
        if((uintptr_t)catalog[middle].base<=address)first=middle+1;
        else last=middle;
    }
    if(!first)return 0;
    const struct jp_simple_asset_region *region=catalog+first-1;
    size_t offset=address-(uintptr_t)region->base;
    if(offset>=region->bytes || offset%element || region->kind!=kind ||
       (region->element!=element && !(kind==JP_SIMPLE_ASSET_DATA && region->element==1)))return 0;
    return (region->bytes-offset)/element;
}

#define TYPED_EXTENT(p,T,kind) extent(p,sizeof(T),_Alignof(T),kind)
#define FLAT_EXTENT(p,T) extent(p,sizeof(T),_Alignof(T),JP_SIMPLE_ASSET_DATA)

static int check_optional_arrays(const NJS_MESHSET *mesh,const struct simple_mesh_span *span)
{
    if((mesh->attrs && FLAT_EXTENT(mesh->attrs,Uint32)<mesh->nbMesh) ||
       (mesh->normals && FLAT_EXTENT(mesh->normals,NJS_VECTOR)<mesh->nbMesh))return 104;
    if(!mesh->vertcolor && !mesh->vertuv)return 0;

    unsigned kind=mesh->type_matId&NJD_MESHSET_MASK;
    size_t index=0,corners=0;
    for(unsigned face=0;face<mesh->nbMesh;face++){
        size_t count=kind==NJD_MESHSET_3?3:4;
        if(kind==NJD_MESHSET_N || kind==NJD_MESHSET_TRIMESH){
            if(index>=span->indices)return 100;
            count=(Uint16)mesh->meshes[index++];
            if(kind==NJD_MESHSET_TRIMESH)count&=0x7fff;
        }
        if(count<3 || count>span->indices-index || count>SIZE_MAX-corners)return 100;
        index+=count;
        corners+=count;
    }
    if((mesh->vertcolor && FLAT_EXTENT(mesh->vertcolor,NJS_COLOR)<corners) ||
       (mesh->vertuv && span->uvs<corners))return 104;
    return 0;
}

static int draw_from_catalog(NJS_MODEL *model)
{
    if(!TYPED_EXTENT(model,NJS_MODEL,JP_SIMPLE_ASSET_MODEL))return 104;
    size_t meshes=TYPED_EXTENT(model->meshsets,NJS_MESHSET,JP_SIMPLE_ASSET_MESHSET);
    size_t points=FLAT_EXTENT(model->points,NJS_POINT3);
    size_t normals=FLAT_EXTENT(model->normals,NJS_VECTOR);
    size_t materials=FLAT_EXTENT(model->mats,NJS_MATERIAL);
    if(model->nbPoint<=0 || (size_t)model->nbPoint>points ||
       (model->normals && (size_t)model->nbPoint>normals) ||
       !model->nbMeshset || model->nbMeshset>meshes || model->nbMeshset>catalog_span_count ||
       !model->nbMat || model->nbMat>materials)return 104;
    for(size_t i=0;i<model->nbMeshset;i++){
        const NJS_MESHSET *mesh=model->meshsets+i;
        struct simple_mesh_span span={
            FLAT_EXTENT(mesh->meshes,Sint16),
            FLAT_EXTENT(mesh->vertuv,NJS_COLOR)
        };
        if(!span.indices || (mesh->vertuv && !span.uvs))return 104;
        int status=check_optional_arrays(mesh,&span);
        if(status)return status;
        catalog_spans[i]=span;
    }
    int32_t projection;
    return jp_simple_draw_model_bounded(model,points,normals,materials,catalog_spans,meshes,&projection);
}

void njSimpleDrawModel(NJS_MODEL *model)
{
    if(first_error)return;
    if(catalog){
        first_error=draw_from_catalog(model);
        return;
    }
    for(size_t i=0;i<registered_count;i++){
        const struct simple_model_span *entry=registered_models+i;
        if(entry->model!=model)continue;
        int32_t projection;
        first_error=jp_simple_draw_model_bounded(model,entry->points,entry->normals,
                       entry->materials,entry->spans,entry->meshsets,&projection);
        return;
    }
    first_error=104; /* No provenance for this SDK model pointer. */
}
