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

#include <string.h>
#include "system/task.h"
#include "player/player.h"
#include "event/event.h"
#include "collision/collision.h"
extern int skip_wait(int left);
extern int skip_owed;

/* Borrowed task records exercise original skip logic without spawning gameplay. */
__declspec(dllexport) int jp_test_event_skip_players(void) {
    struct task tasks[7] = {0};
    struct task_work work[7] = {0};
    struct task_motion motion[7] = {0};
    struct event_work event[7] = {0};
    struct collision_work collision[7] = {0};
    Uint8 saved_index[PLAYER_COUNT];
    NJS_POINT3 saved_pos[PLAYER_HISTORY_STEPS][PLAYER_COUNT];
    Angle saved_ang[PLAYER_HISTORY_STEPS][PLAYER_COUNT][3];
    int old_owed = skip_owed, result = 0;
    static const Float dx[4] = {10,0,-10,0};
    static const Float dz[4] = {0,10,0,-10};
    static const Angle heading[4] = {0,0x4000,0x8000,0xc000};
    for (int i=0;i<PLAYER_COUNT;i++)
        if (player_tasks[i] || player_work[i]) return 1;
    memcpy(saved_index,player_history_index,sizeof saved_index);
    memcpy(saved_pos,player_history_pos,sizeof saved_pos);
    memcpy(saved_ang,player_history_ang,sizeof saved_ang);
    memset(player_history_pos,0,sizeof saved_pos);
    memset(player_history_ang,0,sizeof saved_ang);
    for (int i=0;i<7;i++) {
        tasks[i].work=&work[i];tasks[i].motion=&motion[i];
        work[i].event=&event[i];work[i].collision=&collision[i];
        collision[i].kind=COLLISION_PLAYER;
        PLAYER_VARS(&work[i])->player=(Uint8)i;
        work[i].ang.y=motion[i].aim.y=1234;
        event[i].action=EVENT_ACTION_RUN;
        event[i].move.pos.x=10;event[i].move.pos.y=7;
        player_tasks[i]=&tasks[i];player_work[i]=&work[i];
        player_history_index[i]=(Uint8)(255-i);
    }
    for (int i=0;i<4;i++) { event[i].move.pos.x=dx[i];event[i].move.pos.z=dz[i]; }
    event[4].move.pos.x=1; /* reach threshold is inclusive; Y does not count */
    event[5].action=EVENT_ACTION_NONE;
    work[6].collision=0;
    if (skip_wait(9)!=1 || skip_owed!=8) {result=2;goto done;}
    for (int i=0;i<4;i++) {
        int delta=((work[i].ang.y-heading[i]+0x8000)&0xffff)-0x8000;
        NJS_POINT3 history;
        if (memcmp(&work[i].pos,&event[i].move.pos,sizeof history) ||
            delta < -1 || delta > 1 || motion[i].aim.y!=work[i].ang.y ||
            !player_get_history((Uint8)i,0,&history,0) ||
            memcmp(&history,&work[i].pos,sizeof history)) {result=3+i;goto done;}
    }
    for (int i=4;i<6;i++)
        if(work[i].pos.x || work[i].pos.y || work[i].pos.z ||
           work[i].ang.y!=1234 || motion[i].aim.y!=1234) {result=7;goto done;}
    if(work[6].pos.x!=10 || work[6].pos.y!=7 || work[6].ang.y!=1234 ||
       motion[6].aim.y!=1234) {result=8;goto done;}
    for(int row=0;row<PLAYER_HISTORY_STEPS;row++)for(int slot=0;slot<PLAYER_COUNT;slot++) {
        NJS_POINT3 zero={0};
        NJS_POINT3 *expected=(slot<4 && row==player_history_index[slot])?&work[slot].pos:&zero;
        if(memcmp(&player_history_pos[row][slot],expected,sizeof zero) ||
           player_history_ang[row][slot][0] || player_history_ang[row][slot][1] ||
           player_history_ang[row][slot][2]) {result=9;goto done;}
    }
    /* Repeat at the targets: no new movement or history change. */
    if(skip_wait(1)!=1 || skip_owed!=0) result=10;
done:
    for(int i=0;i<7;i++){player_tasks[i]=0;player_work[i]=0;}
    memcpy(player_history_index,saved_index,sizeof saved_index);
    memcpy(player_history_pos,saved_pos,sizeof saved_pos);
    memcpy(player_history_ang,saved_ang,sizeof saved_ang);
    skip_owed=old_owed;
    return result;
}
