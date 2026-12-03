/* Exercise original event_message_choose from a native event-shaped parent. */
#include "system/bitmap.h"
#include "system/thread.h"
#include "event/play.h"
struct parent_data { void *event; struct bitmap window; };
static int phase, selected;
static void entry(void) {
    phase=1;event_message_show("Choose the second option");
    phase=2;selected=event_message_choose("First option\nSecond option\nThird option");
    phase=3;event_message_close();phase=4;
}
__declspec(dllexport) int jp_test_choice_parent_start(void) {
    phase=0;selected=0;
    return thread_create((void*)entry,0,sizeof(struct parent_data))!=0;
}
__declspec(dllexport) int jp_test_choice_parent_phase(void){return phase;}
__declspec(dllexport) int jp_test_choice_parent_result(void){return selected;}
