#include "jp_native_easy_sdk.h"
static const struct jp_easy_model_span *models;
static size_t model_count,workspace_budget;
static int first_error;
int jp_easy_model_scope_begin(const struct jp_easy_model_span *entries,size_t count,size_t budget){
    if(models)return 104;
    if(!entries || !count || count>65536 || !budget)return 100;
    uintptr_t previous=0;
    for(size_t i=0;i<count;i++){
        uintptr_t address=(uintptr_t)entries[i].model;
        if(!address || address<=previous || !entries[i].spans || !entries[i].meshsets)return 100;
        previous=address;
    }
    models=entries;model_count=count;workspace_budget=budget;first_error=0;return 0;
}
int jp_easy_model_scope_status(void){return first_error;}
int jp_easy_model_scope_end(void){
    if(!models)return 104;
    int result=first_error;models=0;model_count=workspace_budget=0;first_error=0;return result;
}
void _njEasyDrawModel(NJS_MODEL *model){
    if(first_error)return;
    if(!models){first_error=104;return;}
    size_t lo=0,hi=model_count;uintptr_t address=(uintptr_t)model;
    while(lo<hi){size_t middle=lo+(hi-lo)/2;if((uintptr_t)models[middle].model<address)lo=middle+1;else hi=middle;}
    if(lo==model_count || models[lo].model!=model){first_error=103;return;}
    const struct jp_easy_model_span *entry=models+lo;struct jp_easy_calc_work light;Sint32 projection;
    jp_easy_light_snapshot(&light);
    first_error=jp_easy_draw_model_bounded(model,entry->points,entry->normals,entry->materials,
        entry->spans,entry->meshsets,&light,workspace_budget,&projection);
}
void njEasyDrawModel(NJS_MODEL *model){_njEasyDrawModel(model);}
