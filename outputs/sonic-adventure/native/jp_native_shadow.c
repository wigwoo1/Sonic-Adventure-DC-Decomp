#include "jp_native_shadow.h"
#include "system/frame.h"
#include <string.h>
extern Sint32 _stack_size_,_max_stack_size_;
extern NJS_MATRIX *_nj_base_matrix_ptr_,*_nj_current_matrix_ptr_;
int jp_shadow_regular_ready(void);
int jp_shadow_scope_begin(void);
void jp_shadow_original(struct angles *,NJS_POINT3 *,Float);
static int draw_status;
static int finite_value(Float value){Uint32 word;memcpy(&word,&value,4);return (word&0x7f800000u)!=0x7f800000u;}
int jp_shadow_draw_status(void){return draw_status;}
void shadow_draw_at(struct angles *angles,NJS_POINT3 *position,Float scale){
    draw_status=0;if(frame_step!=0)return;
    if(!angles || !position || !finite_value(scale) || !finite_value(position->x) ||
       !finite_value(position->y) || !finite_value(position->z)){draw_status=100;return;}
    if(!jp_shadow_regular_ready()){draw_status=103;return;}
    uintptr_t base=(uintptr_t)_nj_base_matrix_ptr_,current=(uintptr_t)_nj_current_matrix_ptr_;
    if(!base || !current || _stack_size_<1 || _stack_size_>=_max_stack_size_ ||
       current<base || current-base!=(size_t)(_stack_size_-1)*sizeof(NJS_MATRIX)){draw_status=106;return;}
    draw_status=jp_shadow_scope_begin();if(draw_status)return;
    jp_shadow_original(angles,position,scale);draw_status=jp_easy_object_scope_end();
}
