#include "jp_native_easy_model.h"
#include "jp_native_queue.h"
#include "jp_native_frames.h"
#include "jp_native_textures.h"
#include <stdlib.h>
#include <string.h>
void *jp_easy_material_start(NJS_MATERIAL *);
int jp_easy_model_clipped(NJS_MODEL *);
struct easy_batch {size_t offset,bytes;Uint32 flags;};
static Uint32 easy_flags(const NJS_MATERIAL *m){
    Uint32 flags=m->attrflags;
    if(_nj_control_3d_flag_&NJD_CONTROL_3D_CONSTANT_ATTR)flags=(flags&_nj_constant_attr_and_)|_nj_constant_attr_or_;
    return flags;
}
int jp_easy_draw_model_bounded(NJS_MODEL *m,size_t points,size_t normals,size_t materials,
    const struct jp_easy_mesh_span *spans,size_t meshes,const struct jp_easy_calc_work *lighting,
    size_t budget,Sint32 *projection){
    if(!m || !lighting || !projection || !spans || !m->points || !m->normals || !m->mats || !m->meshsets ||
       m->nbPoint<=0 || m->nbPoint>65536 || (size_t)m->nbPoint>points || (size_t)m->nbPoint>normals ||
       !m->nbMeshset || m->nbMeshset>4096 || m->nbMeshset>meshes || !m->nbMat || m->nbMat>materials)return 100;
    size_t blocks=0;uint32_t lanes[2]={0,0};
    for(unsigned i=0;i<m->nbMeshset;i++){
        NJS_MESHSET *mesh=m->meshsets+i;unsigned id=mesh->type_matId&0x3fff,kind=mesh->type_matId&NJD_MESHSET_MASK;
        if(id>=m->nbMat || !mesh->meshes || !mesh->nbMesh || spans[i].indices>(1u<<20) || spans[i].uvs>(1u<<20))return 100;
        if(kind!=NJD_MESHSET_3 && kind!=NJD_MESHSET_4 && kind!=NJD_MESHSET_TRIMESH)return 101;
        Uint32 flags=easy_flags(m->mats+id);size_t pos=0,corners=0,bound=0;
        for(unsigned j=0;j<mesh->nbMesh;j++){
            size_t n=kind==NJD_MESHSET_3?3:4;
            if(kind==NJD_MESHSET_TRIMESH){if(pos>=spans[i].indices)return 100;n=(Uint16)mesh->meshes[pos++]&0x7fff;}
            if(n<3 || n>spans[i].indices-pos)return 100;
            for(size_t k=0;k<n;k++)if(mesh->meshes[pos+k]<0 || mesh->meshes[pos+k]>=m->nbPoint)return 100;
            pos+=n;corners+=n;bound+=kind==NJD_MESHSET_3?4:kind==NJD_MESHSET_4?12:(n-2)*4;
        }
        if(flags&NJD_FLAG_USE_TEXTURE){
            if(!mesh->vertuv || corners>spans[i].uvs || !jp_renderer_texture_lookup(_nj_current_texlist,m->mats[id].attr_texId&0x3fffffff))return 103;
        }
        unsigned lane=!!(flags&NJD_FLAG_USE_ALPHA);
        if(bound>UINT32_MAX-1-lanes[lane])return 100;
        lanes[lane]+=(uint32_t)bound+1;blocks+=bound;
    }
    size_t record_bytes=(size_t)m->nbPoint*16,meta_bytes=(size_t)m->nbMeshset*sizeof(struct easy_batch),texture_bytes=(size_t)m->nbMeshset*4;
    if(blocks>SIZE_MAX/32 || record_bytes>budget || meta_bytes>budget-record_bytes || texture_bytes>budget-record_bytes-meta_bytes || blocks*32>budget-record_bytes-meta_bytes-texture_bytes)return 102;
    if(jp_easy_model_clipped(m)){*projection=-1;return 0;}
    size_t cost=record_bytes+meta_bytes+texture_bytes+blocks*32;
    unsigned char *storage=malloc(cost);if(!storage)return 102;
    struct jp_easy_projected_point *records=(void *)storage;struct easy_batch *batches=(void *)(storage+record_bytes);
    uint32_t *textures=(void *)(storage+record_bytes+meta_bytes);unsigned char *packets=(void *)(storage+record_bytes+meta_bytes+texture_bytes);
    struct jp_easy_calc_work w=*lighting;w.point_count=m->nbPoint;w.queue_points=w.cache_points=records;w.points=m->points;w.normals=m->normals;
    Sint32 behind;int status=jp_easy_project(&w,record_bytes,points,normals,&behind);unsigned texture_count=0;size_t offset=0;
    Int saved_vertices=_nj_calc_vertex_;if(!status)_nj_calc_vertex_+=m->nbPoint;
    if(!status && behind==m->nbPoint){*projection=behind;free(storage);return 0;}
    Int saved_calc=_nj_calc_polygon_,saved_draw=_nj_draw_polygon_;
    struct jp_easy_projection screen={w.projection_x,w.projection_y,w.center_x,w.center_y};
    for(unsigned i=0;!status && i<m->nbMeshset;i++){
        NJS_MESHSET *mesh=m->meshsets+i;unsigned id=mesh->type_matId&0x3fff;Uint32 flags=easy_flags(m->mats+id);size_t written;
        status=jp_easy_emit_mesh(mesh,spans[i].indices,spans[i].uvs,records,m->nbPoint,!!(flags&NJD_FLAG_USE_TEXTURE),behind!=0,&screen,packets+offset,blocks*32-offset,&written);
        if(status)break;
        batches[i]=(struct easy_batch){offset,written,flags};offset+=written;
        if(flags&NJD_FLAG_USE_TEXTURE){const NJS_TEXMEMLIST *t=jp_renderer_texture_lookup(_nj_current_texlist,m->mats[id].attr_texId&0x3fffffff);textures[texture_count++]=t->texparambuffer&0x001fffff;}
    }
    for(unsigned lane=0;!status && lane<2;lane++)if(lanes[lane])status=jp_queue_reserve(lane,lanes[lane]);
    if(!status && texture_count)status=jp_frames_prepare_textures(textures,texture_count);
    if(status){_nj_calc_vertex_=saved_vertices;_nj_calc_polygon_=saved_calc;_nj_draw_polygon_=saved_draw;free(storage);return status;}
    njGetkmPointer();
    for(unsigned i=0;i<m->nbMeshset;i++){
        void *start=jp_easy_material_start(m->mats+(m->meshsets[i].type_matId&0x3fff));
        if(!start){status=jp_queue_status();break;}
        memcpy(start,packets+batches[i].offset,batches[i].bytes);
        njEndVertex((Uint32 *)((unsigned char *)start+batches[i].bytes));
        if((status=jp_queue_status())!=0)break;
    }
    njSetkmPointer();if(!status)status=jp_queue_status();
    if(!status)*projection=behind;
    free(storage);return status;
}
