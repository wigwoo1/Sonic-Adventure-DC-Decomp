/* Real original fade calls execute on native fiber stacks. */
#include "system/bitmap.h"
#include "system/thread.h"
static struct bitmap window;
static int mode, phase;
static void entry(void) {
    phase=1;
    switch(mode) {
    case 0:bitmap_fade_in(&window);break;
    case 1:bitmap_fade_out(&window);break;
    case 2:bitmap_fade_in_text(&window);break;
    case 3:bitmap_fade_out_text(&window);break;
    default:bitmap_wait(&window,3);break;
    }
    phase=2;
}
__declspec(dllexport) int jp_test_bitmap_fade_start(int kind,int back,int text) {
    struct bitmap blank={0};window=blank;
    window.mode=BITMAP_PLAIN;window.y=176;window.height=128;
    window.back_color.color=((Uint32)back<<24)|0xff0000;
    window.text_color.color=(Uint32)text<<24;
    mode=kind;phase=0;
    return thread_create((void*)entry,0,0)!=0;
}
__declspec(dllexport) int jp_test_bitmap_fade_state(void) {
    return (phase<<16)|(window.back_color.argb.a<<8)|window.text_color.argb.a;
}
