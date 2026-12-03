#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "jp_native_scheduler.h"
static char trace[64],ended[32];static int used,done,allocations,fail;
static struct jp_thread *victim;
static int cancellation_returned,survivor_ran;
static int restart_returned,replacement_runs;
static void *allocate(size_t n){if(fail)return NULL;void *p=malloc(n);if(p)allocations++;return p;}
static void release(void *p){allocations--;free(p);}
static void destructor(void){int *id=jp_scheduler_data(NULL);assert(id);ended[done++]=(char)('0'+*id);}
static void cancel(void *arg)
{
    int *id=jp_scheduler_data(NULL);*id=7;
    assert(jp_scheduler_destructor(NULL,destructor)==0);
    jp_scheduler_destroy(arg?victim:jp_scheduler_current());
    cancellation_returned=1;
}
static void survivor(void *arg){(void)arg;survivor_ran++;}
static void replacement(void *arg)
{
    assert(arg==(void *)(intptr_t)91);
    assert(*(int *)jp_scheduler_data(NULL)==8);
    replacement_runs++;
    assert(jp_scheduler_yield()==0);
}
static void restarting(void *arg)
{
    *(int *)jp_scheduler_data(NULL)=8;
    assert(jp_scheduler_destructor(NULL,destructor)==0);
    if(arg)jp_scheduler_restart(NULL,replacement,(void *)(intptr_t)91);
    else assert(jp_scheduler_yield()==0);
    restart_returned=1;
}
static void waiting_parent(void *arg)
{
    (void)arg;*(int *)jp_scheduler_data(NULL)=6;
    assert(jp_scheduler_destructor(NULL,destructor)==0);
    assert(jp_scheduler_yield()==0);
    cancellation_returned=1;
}
static void worker(void *arg)
{
    int id=(int)(intptr_t)arg;volatile int local=id*100;
    int *data=jp_scheduler_data(NULL);assert(data&&*data==0);*data=id;
    assert(jp_scheduler_destructor(NULL,destructor)==0);
    for(int i=0;i<3;i++){
        assert(local==id*100+i);local++;
        trace[used++]=(char)('0'+id);
        assert(jp_scheduler_step()==2);
        assert(jp_scheduler_yield()==0);
    }
}
int main(void)
{
    assert(jp_scheduler_initialize(allocate,release)==0);
    fail=1;assert(!jp_scheduler_create(NULL,worker,NULL,4));fail=0;
    struct jp_thread *a=jp_scheduler_create(NULL,worker,(void *)(intptr_t)1,4);
    struct jp_thread *b=jp_scheduler_create(a,worker,(void *)(intptr_t)2,4);
    assert(a&&b&&jp_scheduler_create(b,worker,(void *)(intptr_t)3,4));
    assert(jp_scheduler_create(a,worker,(void *)(intptr_t)4,4));
    assert(jp_scheduler_create(NULL,worker,(void *)(intptr_t)5,4));
    for(int i=0;i<3;i++)assert(jp_scheduler_step()==0);
    assert(used==15&&!memcmp(trace,"123451234512345",15)&&done==0);
    assert(jp_scheduler_step()==0);
    assert(done==5&&!memcmp(ended,"32415",5)&&allocations==0);
    assert(jp_scheduler_step()==0&&jp_scheduler_shutdown()==0);
    assert(jp_scheduler_initialize(allocate,release)==0);
    a=jp_scheduler_create(NULL,worker,NULL,4);
    assert(a&&jp_scheduler_create(a,worker,NULL,4));
    assert(jp_scheduler_destroy(a)==0&&allocations==0);
    assert(jp_scheduler_shutdown()==0);
    for(int ancestor=0;ancestor<2;ancestor++){
        done=0;survivor_ran=0;
        assert(jp_scheduler_initialize(allocate,release)==0);
        if(ancestor){
            victim=jp_scheduler_create(NULL,waiting_parent,NULL,4);assert(victim);
            assert(jp_scheduler_create(victim,cancel,(void *)(intptr_t)1,4));
        }else assert(jp_scheduler_create(NULL,cancel,NULL,4));
        assert(jp_scheduler_create(NULL,survivor,NULL,0));
        assert(jp_scheduler_step()==0&&survivor_ran==1&&!cancellation_returned);
        assert(done==(ancestor?2:1)&&ended[0]=='7');
        if(ancestor)assert(ended[1]=='6');
        assert(allocations==0&&jp_scheduler_shutdown()==0);
    }
    for(int self=0;self<2;self++){
        done=0;replacement_runs=0;
        assert(jp_scheduler_initialize(allocate,release)==0);
        a=jp_scheduler_create(NULL,restarting,(void *)(intptr_t)self,4);assert(a);
        assert(jp_scheduler_create(a,worker,(void *)(intptr_t)9,4));
        assert(jp_scheduler_step()==0&&!restart_returned);
        if(!self){
            assert(jp_scheduler_restart(a,replacement,(void *)(intptr_t)91)==0);
            assert(replacement_runs==0&&done==0);
            assert(jp_scheduler_step()==0);
        }
        assert(replacement_runs==1&&done==0&&!restart_returned);
        assert(jp_scheduler_step()==0&&done==2&&ended[0]=='9'&&ended[1]=='8');
        assert(allocations==0&&jp_scheduler_shutdown()==0);
    }
    used=done=0;
    assert(jp_scheduler_initialize(allocate,release)==0);
    a=jp_scheduler_create(NULL,worker,(void *)(intptr_t)1,4);
    b=jp_scheduler_create(NULL,worker,(void *)(intptr_t)4,4);assert(a&&b);
    struct jp_thread *inserted=jp_scheduler_insert_before(b,worker,(void *)(intptr_t)2,4);
    assert(inserted&&jp_scheduler_create(inserted,worker,(void *)(intptr_t)3,4));
    assert(jp_scheduler_insert_before(a,worker,(void *)(intptr_t)5,4));
    fail=1;assert(!jp_scheduler_insert_before(b,worker,NULL,4));fail=0;
    assert(jp_scheduler_step()==0&&used==5&&!memcmp(trace,"51234",5));
    assert(jp_scheduler_shutdown()==0&&allocations==0);
    used=done=0;
    assert(jp_scheduler_initialize(allocate,release)==0);
    a=jp_scheduler_create(NULL,worker,(void *)(intptr_t)1,4);assert(a);
    b=jp_scheduler_create(a,worker,(void *)(intptr_t)2,4);assert(b);
    assert(jp_scheduler_create(a,worker,(void *)(intptr_t)3,4));
    assert(jp_scheduler_insert_before(b,worker,(void *)(intptr_t)4,4));
    assert(jp_scheduler_create(NULL,worker,(void *)(intptr_t)5,4));
    assert(jp_scheduler_step()==0&&used==5&&!memcmp(trace,"12345",5));
    assert(jp_scheduler_shutdown()==0&&allocations==0);
    used=done=0;
    assert(jp_scheduler_initialize(allocate,release)==0);
    assert(jp_scheduler_create(NULL,worker,(void *)(intptr_t)4,4));
    a=jp_scheduler_create_root_child(worker,(void *)(intptr_t)1,4);assert(a);
    assert(jp_scheduler_create(a,worker,(void *)(intptr_t)2,4));
    assert(jp_scheduler_insert_before(a,worker,(void *)(intptr_t)3,4));
    assert(jp_scheduler_create(NULL,worker,(void *)(intptr_t)5,4));
    for(int i=0;i<3;i++)assert(jp_scheduler_step()==0);
    assert(used==15&&!memcmp(trace,"123451234512345",15));
    assert(jp_scheduler_step()==0&&done==5&&!memcmp(ended,"21345",5));
    assert(jp_scheduler_shutdown()==0&&allocations==0);
    puts("VERIFIED: separate root children/siblings, distinct insertion, restart, cancellation, cleanup");
    return 0;
}
