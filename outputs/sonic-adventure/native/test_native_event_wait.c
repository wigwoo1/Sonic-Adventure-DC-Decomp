/* Native callbacks keep Python off fiber stacks while qualifying event waits. */
#include "system/thread.h"
#include "system/bitmap.h"
#include "event/play.h"
struct fixture_data { void *event; struct bitmap window; };
static int phase, wait_steps;
static void entry(void) {
    struct fixture_data *data = thread_get_data(0);
    data->window.mode = BITMAP_EVENT;
    event_wait(0);
    phase = 1;
    event_wait(wait_steps);
    phase = 2;
}
__declspec(dllexport) int jp_test_event_wait_start(int steps) {
    phase = 0; wait_steps = steps;
    return thread_create((void *)entry, 0, sizeof(struct fixture_data)) != 0;
}
__declspec(dllexport) int jp_test_event_wait_phase(void) { return phase; }
