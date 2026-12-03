#include "jp_native_easy_object.h"
#include <stdlib.h>
#define EASY_UNIT (NJD_EVAL_UNIT_POS|NJD_EVAL_UNIT_ANG|NJD_EVAL_UNIT_SCL)
extern Sint32 _stack_size_,_max_stack_size_;
extern NJS_MATRIX *_nj_base_matrix_ptr_,*_nj_current_matrix_ptr_;
void jp_easy_object_original(NJS_OBJECT *);
static NJS_OBJECT *const *objects;
static const struct jp_easy_model_span *model_spans;
static size_t object_count,model_count,visit_limit;
static int first_error;
struct graph_node {size_t child,sibling,visits,pushes,recursion;unsigned char color,push;};
struct graph_frame {size_t index;unsigned phase;};
static size_t object_index(NJS_OBJECT *object){
    size_t lo=0,hi=object_count;uintptr_t address=(uintptr_t)object;
    while(lo<hi){size_t mid=lo+(hi-lo)/2;if((uintptr_t)objects[mid]<address)lo=mid+1;else hi=mid;}
    return lo<object_count && objects[lo]==object?lo:SIZE_MAX;
}
static int model_registered(NJS_MODEL *model){
    size_t lo=0,hi=model_count;uintptr_t address=(uintptr_t)model;
    while(lo<hi){size_t mid=lo+(hi-lo)/2;if((uintptr_t)model_spans[mid].model<address)lo=mid+1;else hi=mid;}
    return lo<model_count && model_spans[lo].model==model;
}
int jp_easy_object_scope_begin(NJS_OBJECT *const *entries,size_t count,
    const struct jp_easy_model_span *models,size_t models_count,size_t budget,size_t limit){
    if(objects)return 104;
    if(!entries || !count || count>65536 || !limit || limit>65536)return 100;
    uintptr_t previous=0;
    for(size_t i=0;i<count;i++){
        uintptr_t address=(uintptr_t)entries[i];if(!address || address<=previous)return 100;
        previous=address;
    }
    int result=jp_easy_model_scope_begin(models,models_count,budget);if(result)return result;
    objects=entries;object_count=count;model_spans=models;model_count=models_count;
    visit_limit=limit;first_error=0;return 0;
}
int jp_easy_object_scope_status(void){return first_error?first_error:jp_easy_model_scope_status();}
int jp_easy_object_scope_end(void){
    if(!objects)return 104;
    int result=jp_easy_object_scope_status(),retired=jp_easy_model_scope_end();
    objects=0;object_count=model_count=visit_limit=0;model_spans=0;first_error=0;
    return result?result:retired;
}
static int graph_check(NJS_OBJECT *root){
    size_t start=object_index(root);if(start==SIZE_MAX)return 103;
    uintptr_t base=(uintptr_t)_nj_base_matrix_ptr_,current=(uintptr_t)_nj_current_matrix_ptr_;
    if(!base || !current || _stack_size_<1 || _max_stack_size_<_stack_size_ ||
       current<base || current-base!=(size_t)(_stack_size_-1)*sizeof(NJS_MATRIX))return 106;
    struct graph_node *nodes=calloc(object_count,sizeof(*nodes));
    struct graph_frame *frames=malloc(object_count*sizeof(*frames));
    if(!nodes || !frames){free(nodes);free(frames);return 102;}
    size_t top=1;frames[0]=(struct graph_frame){start,0};int result=0;
    while(top && !result){
        struct graph_frame *frame=frames+top-1;struct graph_node *node=nodes+frame->index;
        if(!frame->phase){
            NJS_OBJECT *object=objects[frame->index];node->color=1;
            node->push=(object->evalflags&EASY_UNIT)!=EASY_UNIT;
            node->child=node->sibling=SIZE_MAX;
            if(!(object->evalflags&NJD_EVAL_HIDE) && !model_registered(object->model)){result=103;break;}
            if(!(object->evalflags&NJD_EVAL_BREAK)){
                node->child=object_index(object->child);if(node->child==SIZE_MAX){result=103;break;}
            }
            if(object->sibling){node->sibling=object_index(object->sibling);if(node->sibling==SIZE_MAX){result=103;break;}}
            frame->phase=1;
        }
        if(frame->phase<3){
            size_t edge=frame->phase++==1?node->child:node->sibling;
            if(edge!=SIZE_MAX){
                if(nodes[edge].color==1){result=105;break;}
                if(!nodes[edge].color){frames[top++]=(struct graph_frame){edge,0};continue;}
            }
            continue;
        }
        node->visits=1;node->pushes=node->push;node->recursion=1;
        if(node->child!=SIZE_MAX){
            struct graph_node *child=nodes+node->child;node->visits+=child->visits;
            node->pushes=node->push+child->pushes;node->recursion=1+child->recursion;
        }
        if(node->sibling!=SIZE_MAX){
            struct graph_node *sibling=nodes+node->sibling;node->visits+=sibling->visits;
            if(node->pushes<sibling->pushes)node->pushes=sibling->pushes;
            if(node->recursion<sibling->recursion)node->recursion=sibling->recursion;
        }
        if(node->visits>visit_limit || node->recursion>128 ||
           node->pushes>(size_t)(_max_stack_size_-_stack_size_)){result=106;break;}
        node->color=2;--top;
    }
    free(nodes);free(frames);return result;
}
void _njEasyDrawObject(NJS_OBJECT *root){
    if(jp_easy_object_scope_status())return;
    if(!objects){first_error=104;return;}
    first_error=graph_check(root);if(!first_error)jp_easy_object_original(root);
}
void njEasyDrawObject(NJS_OBJECT *root){_njEasyDrawObject(root);}
