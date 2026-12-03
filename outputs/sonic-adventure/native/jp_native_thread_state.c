/* Authored game-facing adapters, compiled against the pinned game header.
 * Opaque thread handles retain their full native width. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <limits.h>
#include "system/thread.h"
#include "jp_native_scheduler.h"
#include "jp_native_thread_init.h"
static void *(*heap_allocate)(int);
static void (*heap_release)(void *);
struct thread *thread_current;
static void observe_identity(struct jp_thread *p){thread_current=(struct thread *)p;}
int jp_thread_bind_heap(void *(*a)(int),void (*f)(void *))
{
    if(!a||!f)return 1;
    if(jp_scheduler_is_initialized())return 2;
    heap_allocate=a;heap_release=f;return 0;
}
static void *allocate_record(size_t bytes)
{return bytes>INT_MAX?NULL:heap_allocate((int)bytes);}
int jp_thread_initialize_checked(void)
{
    if(!heap_allocate||!heap_release)return 1;
    int rc=jp_scheduler_state(NULL)?jp_scheduler_reset_empty():
        jp_scheduler_initialize(allocate_record,heap_release);
    if(rc)return rc;
    return jp_scheduler_observe_current(observe_identity);
}
void thread_init(void){if(jp_thread_initialize_checked())ExitProcess(84);}
static struct jp_thread_state *state(struct thread *p)
{
    struct jp_thread_state *s=jp_scheduler_state((struct jp_thread *)p);
    if(!s)ExitProcess(84);
    return s;
}
void *thread_get_data(struct thread *p)
{return jp_scheduler_data((struct jp_thread *)p);}
void thread_set_status(struct thread *p,int value)
{state(p)->status=value;}
int thread_get_status(struct thread *p)
{return state(p)->status;}
void thread_set_unk_1c(struct thread *p,int value)
{state(p)->unk_1c=value;}
int thread_get_unk_1c(struct thread *p)
{return state(p)->unk_1c;}
void thread_set_destructor(struct thread *p,void (*destroy)(void))
{if(jp_scheduler_destructor((struct jp_thread *)p,destroy))ExitProcess(84);}
void thread_yield(void)
{
    int rc=jp_scheduler_current()?jp_scheduler_yield():jp_scheduler_step();
    if(rc)ExitProcess(84);
}
void thread_start(struct thread *p,void *entry,void *arg)
{if(jp_scheduler_restart((struct jp_thread *)p,(void (*)(void *))entry,arg))ExitProcess(84);}
void thread_destroy(struct thread *p)
{if(jp_scheduler_destroy((struct jp_thread *)p))ExitProcess(84);}
void thread_destroy_all(void)
{if(jp_scheduler_destroy_all())ExitProcess(84);}
void thread_exit(void)
{if(jp_scheduler_destroy(jp_scheduler_current()))ExitProcess(84);}
/* Dreamcast size combined record, data and downward-growing stack. Native
 * stacks are separate; retain the whole requested/default budget as data.
 * Native record overhead is additional. Negative sizes are invalid. */
struct thread *thread_create(void *entry,void *arg,int size)
{
    if(size<0)return NULL;
    return (struct thread *)jp_scheduler_create(NULL,(void (*)(void *))entry,arg,size?(size_t)size:4096);
}
struct thread *thread_create_child(struct thread *parent,void *entry,void *arg,int size)
{
    if(size<0)return NULL;
    struct jp_thread *p=parent?(struct jp_thread *)parent:jp_scheduler_current();
    if(p==jp_scheduler_root())p=NULL;
    size_t bytes=size?(size_t)size:4096;
    return (struct thread *)(p?jp_scheduler_create(p,(void (*)(void *))entry,arg,bytes):
        jp_scheduler_create_root_child((void (*)(void *))entry,arg,bytes));
}
struct thread *thread_insert_before(struct thread *before,void *entry,void *arg,int size)
{
    if(size<0)return NULL;
    return (struct thread *)jp_scheduler_insert_before((struct jp_thread *)before,(void (*)(void *))entry,arg,size?(size_t)size:4096);
}
