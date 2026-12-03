/* Fixture drives real event-message calls from a native fiber. */
#include "system/bitmap.h"
#include "system/thread.h"
#include "event/play.h"
struct dialogue_data { void *event; struct bitmap window; };
static int phase, released;
static void entry(void) {
    struct dialogue_data *data=thread_get_data(0);
    phase=1;event_message_show("Original event dialogue");
    phase=2;event_wait(2);
    event_message_show("Replacement message");
    phase=3;event_wait(2);
    phase=4;event_message_clear();
    phase=5;event_message_close();
    released=!data->window.pixels && !data->window.texlist.textures;
    event_message_close();phase=6;
}
__declspec(dllexport) int jp_test_event_dialogue_start(void) {
    phase=0;released=0;
    return thread_create((void*)entry,0,sizeof(struct dialogue_data))!=0;
}
__declspec(dllexport) int jp_test_event_dialogue_phase(void){return phase;}
__declspec(dllexport) int jp_test_event_dialogue_released(void){return released;}

static int requested_steps;
static void timed_entry(void) {
    struct dialogue_data *data=thread_get_data(0);
    phase=1;event_message_wait(requested_steps,"Timed original dialogue");
    phase=2;event_wait(1);
    phase=5;event_message_close();
    released=!data->window.pixels && !data->window.texlist.textures;
    phase=6;
}
__declspec(dllexport) int jp_test_event_timed_start(int steps) {
    phase=0;released=0;requested_steps=steps;
    return thread_create((void*)timed_entry,0,sizeof(struct dialogue_data))!=0;
}
