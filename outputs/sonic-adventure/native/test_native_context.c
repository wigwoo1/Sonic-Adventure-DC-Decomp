#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include "jp_native_context.h"
static struct jp_context *a,*b;
static int visits[2],returned;
static int handoff,cancelled_return;
static void receiver(void *unused)
{
    (void)unused;assert(handoff==1);handoff=2;
    assert(jp_context_switch(a)==0);
    assert(handoff==3);handoff=4;
}
static void sender(void *unused)
{
    (void)unused;volatile int local=47;handoff=1;
    assert(jp_context_switch(b)==0);
    assert(local==47&&handoff==2);handoff=3;
    assert(jp_context_switch(b)==0);
    assert(local==47&&handoff==4);handoff=5;
}
static void suspended(void *unused)
{
    (void)unused;assert(jp_context_switch(NULL)==0);
    cancelled_return=1;
}
static void worker(void *arg)
{
    int id=(int)(intptr_t)arg;
    volatile uint64_t sentinel=UINT64_C(0x123456789abcdef0)+(unsigned)id;
    volatile double value=1.25+id;
    for(int i=0;i<1000;i++){
        assert(sentinel==UINT64_C(0x123456789abcdef0)+(unsigned)id);
        assert(value==1.25+id+i*.5);
        assert(jp_context_destroy(id?b:a)==2);
        visits[id]++;value+=.5;
        assert(jp_context_switch(NULL)==0);
    }
    returned++;
}
static DWORD WINAPI foreign(void *unused)
{
    (void)unused;
    assert(jp_context_switch(a)==3);
    assert(jp_context_destroy(a)==3);
    assert(jp_context_shutdown()==3);
    return 0;
}
int main(void)
{
    assert(jp_context_shutdown()==2);
    assert(jp_context_initialize()==0);
    assert(jp_context_initialize()==2);
    assert(!jp_context_create(NULL,NULL,65536));
    assert(!jp_context_create(worker,NULL,1));
    a=jp_context_create(worker,NULL,1024*1024);
    b=jp_context_create(worker,(void *)(intptr_t)1,1024*1024);
    assert(a&&b&&a!=b);
    HANDLE thread=CreateThread(NULL,0,foreign,NULL,0,NULL);assert(thread);
    assert(WaitForSingleObject(thread,5000)==WAIT_OBJECT_0);CloseHandle(thread);
    assert(jp_context_shutdown()==2);
    for(int i=0;i<1000;i++){
        assert(jp_context_switch(a)==0&&visits[0]==i+1&&visits[1]==i);
        assert(jp_context_switch(b)==0&&visits[1]==i+1);
    }
    assert(!returned);
    assert(jp_context_switch(a)==0&&jp_context_finished(a)==1);
    assert(jp_context_switch(b)==0&&jp_context_finished(b)==1&&returned==2);
    assert(jp_context_switch(a)==1);
    assert(jp_context_destroy(a)==0&&jp_context_destroy(b)==0);
    a=jp_context_create(sender,NULL,1024*1024);
    b=jp_context_create(receiver,NULL,1024*1024);assert(a&&b);
    assert(jp_context_switch(a)==0&&handoff==4);
    assert(jp_context_finished(b)==1&&jp_context_finished(a)==0);
    assert(jp_context_destroy(b)==0);
    assert(jp_context_switch(a)==0&&handoff==5&&jp_context_finished(a)==1);
    assert(jp_context_destroy(a)==0);
    a=jp_context_create(suspended,NULL,1024*1024);assert(a);
    assert(jp_context_switch(a)==0&&!cancelled_return);
    assert(jp_context_destroy(a)==0&&!cancelled_return);
    assert(jp_context_shutdown()==0&&!IsThreadAFiber());
    assert(jp_context_initialize()==0&&jp_context_shutdown()==0);
    void *borrowed=ConvertThreadToFiberEx(NULL,FIBER_FLAG_FLOAT_SWITCH);assert(borrowed);
    assert(jp_context_initialize()==0);
    a=jp_context_create(suspended,NULL,1024*1024);assert(a);
    assert(jp_context_switch(a)==0&&jp_context_destroy(a)==0);
    assert(jp_context_shutdown()==0&&IsThreadAFiber()&&GetCurrentFiber()==borrowed);
    assert(ConvertFiberToThread());
    puts("VERIFIED: owned/borrowed root lifetime, resumptions, handoff, cancellation and cleanup");
    return 0;
}
