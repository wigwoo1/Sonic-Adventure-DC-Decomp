/* All fiber callbacks stay in native code. Heap functions are the actual
 * private game runtime's exports, supplied by the verifier. */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
static FILE *diagnostic;
static LONG CALLBACK trace_exception(EXCEPTION_POINTERS *info)
{
    if(diagnostic){fprintf(diagnostic,"native exception %08lx at %p\n",info->ExceptionRecord->ExceptionCode,info->ExceptionRecord->ExceptionAddress);fflush(diagnostic);}
    return EXCEPTION_CONTINUE_SEARCH;
}
__declspec(dllexport) void jp_test_scheduler_log(const wchar_t *path)
{if(diagnostic)fclose(diagnostic);diagnostic=NULL;(void)_wfopen_s(&diagnostic,path,L"w");}
#undef assert
#define assert(condition) do { if(diagnostic) { fprintf(diagnostic,"checking line %d: %s\n",__LINE__,#condition); fflush(diagnostic); } if(!(condition)) { FILE *out=diagnostic?diagnostic:stderr; fprintf(out,"scheduler heap assertion line %d: %s\n",__LINE__,#condition); fflush(out); exit(90); } } while(0)
#include "jp_native_thread_init.h"
#include <string.h>
#include "jp_native_scheduler.h"
#include "system/thread.h"
static int completed;
static int destructed;
static void destructor(void)
{
    assert(thread_current==(struct thread *)jp_scheduler_current());
    assert(thread_get_status(NULL)==17&&thread_get_unk_1c(NULL)==-29);
    assert(thread_get_data(NULL)==jp_scheduler_data(NULL));
    destructed++;
}
static void worker(void *arg)
{
    struct thread *identity=thread_current;
    assert(identity&&(struct jp_thread *)identity==jp_scheduler_current());
    unsigned char *data=thread_get_data(NULL);
    assert(thread_get_status(NULL)==0&&thread_get_unk_1c(NULL)==0);
    thread_set_status(NULL,17);thread_set_unk_1c(NULL,-29);
    thread_set_destructor(NULL,destructor);
    unsigned char marker=(unsigned char)(size_t)arg;
    for(int i=0;i<4096;i++)assert(data[i]==0);
    memset(data,marker,4096);
    thread_yield();
    assert(thread_current==identity);
    for(int i=0;i<4096;i++)assert(data[i]==marker);
    completed++;
}
static int switched,old_returned;
static void replacement(void *arg)
{
    assert(arg==(void *)7&&thread_get_status(NULL)==17);
    switched++;
    thread_exit();
    old_returned++;
}
static void restart_self(void *arg)
{
    (void)arg;thread_set_status(NULL,17);thread_set_unk_1c(NULL,-29);
    thread_set_destructor(NULL,destructor);
    thread_start(NULL,(void *)replacement,(void *)7);
    old_returned++;
}
static void spawning_parent(void *arg)
{
    (void)arg;
    assert(thread_create_child(NULL,(void *)worker,(void *)9,0));
    thread_yield();
    /* Return destroys the still-yielded child. */
}
__declspec(dllexport) int jp_test_scheduler_heap(void *(*a)(int),void (*f)(void *),void (*stats)(int *,int *))
{
    int before_total,before_largest,active_total,active_largest,after_total,after_largest;
    assert(jp_thread_bind_heap(a,f)==0);completed=destructed=0;
    stats(&before_total,&before_largest);
    assert(before_total>=0&&before_largest>=0);
    void *exception_trace=AddVectoredExceptionHandler(1,trace_exception);
    int initialization=jp_thread_initialize_checked();
    if(diagnostic){fprintf(diagnostic,"initialization result %d, Windows error %lu, fiber %d\n",initialization,GetLastError(),IsThreadAFiber());fflush(diagnostic);}
    assert(initialization==0);
    if(exception_trace)RemoveVectoredExceptionHandler(exception_trace);
    assert(thread_current==(struct thread *)jp_scheduler_root());
    assert(jp_thread_bind_heap(a,f)==2);
    struct thread *parent=thread_create((void *)worker,(void *)1,0);assert(parent);
    assert(thread_create_child(parent,(void *)worker,(void *)2,0));
    assert(thread_create_child(thread_current,(void *)worker,(void *)3,0));
    stats(&active_total,&active_largest);assert(active_total<before_total);
    assert(jp_scheduler_reset_empty()==2);
    thread_yield();assert(completed==0);
    assert(thread_get_status((struct thread *)parent)==17);
    assert(thread_get_unk_1c((struct thread *)parent)==-29);
    thread_yield();assert(completed==2); /* Parent retires its child. */
    assert(destructed==3);
    stats(&after_total,&after_largest);
    assert(after_total==before_total&&after_largest==before_largest);
    /* Exhaust the real arena with suspended/unstarted thread records. */
    int count=0;
    while(thread_create((void *)worker,(void *)4,0)){count++;assert(count<10000);}
    assert(count>0);
    thread_destroy_all();
    stats(&after_total,&after_largest);
    assert(after_total==before_total&&after_largest==before_largest);
    /* Stage cleanup leaves the scheduler usable for a later event. */
    assert(jp_scheduler_create(NULL,worker,(void *)5,4096));
    thread_yield();
    thread_destroy_all();
    assert(destructed==4);
    assert(jp_scheduler_create(NULL,restart_self,NULL,4096));
    thread_yield();assert(switched==1&&!old_returned&&destructed==5);
    struct jp_thread *suspended=jp_scheduler_create(NULL,worker,(void *)6,4096);assert(suspended);
    thread_yield();
    thread_start((struct thread *)suspended,(void *)replacement,(void *)7);
    thread_yield();assert(switched==2&&!old_returned&&destructed==6);
    suspended=jp_scheduler_create(NULL,worker,(void *)8,4096);assert(suspended);
    thread_yield();thread_destroy((struct thread *)suspended);assert(destructed==7);
    assert(jp_scheduler_shutdown()==0);
    assert(destructed==7);
    thread_init();
    assert(jp_thread_bind_heap(a,f)==2);
    assert(!thread_create((void *)worker,NULL,-1));
    assert(!thread_create(NULL,NULL,0));
    parent=thread_create((void *)spawning_parent,NULL,32);assert(parent);
    struct thread *inserted=thread_insert_before(parent,(void *)worker,(void *)10,0);assert(inserted);
    assert(!thread_create_child(parent,(void *)worker,NULL,-1));
    assert(!thread_insert_before(parent,(void *)worker,NULL,-1));
    thread_yield();assert(destructed==7);
    thread_yield();assert(destructed==9);
    thread_set_status(thread_current,123);assert(thread_get_status(NULL)==123);
    thread_init();assert(thread_get_status(thread_current)==0);
    assert(jp_scheduler_shutdown()==0);
    assert(!thread_current);
    stats(&after_total,&after_largest);
    assert(after_total==before_total&&after_largest==before_largest);
    return count;
}
