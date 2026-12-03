#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include "jp_native_context.h"
struct jp_context {
    struct jp_context *next;
    void *fiber;
    void (*entry)(void *);
    void *arg;
    int finished;
};
static DWORD owner;
static void *root;
static int converted;
static struct jp_context *contexts,*current;
static int access_context(void){return !owner?2:owner!=GetCurrentThreadId()?3:0;}
static int known(struct jp_context *p){for(struct jp_context *q=contexts;q;q=q->next)if(p==q)return 1;return 0;}
static VOID WINAPI enter_context(void *arg)
{
    struct jp_context *p=arg;
    p->entry(p->arg);
    p->finished=1;current=NULL;
    SwitchToFiber(root);
    /* Completed contexts are never resumable. */
    ExitProcess(80);
}
int jp_context_initialize(void)
{
    if(owner)return owner==GetCurrentThreadId()?2:3;
    converted=!IsThreadAFiber();
    root=converted?ConvertThreadToFiberEx(NULL,FIBER_FLAG_FLOAT_SWITCH):GetCurrentFiber();
    if(!root)return 4;
    owner=GetCurrentThreadId();return 0;
}
struct jp_context *jp_context_create(void (*entry)(void *),void *arg,size_t reserve)
{
    if(access_context()||!entry||reserve<65536||reserve>(size_t)64*1024*1024)return NULL;
    struct jp_context *p=HeapAlloc(GetProcessHeap(),HEAP_ZERO_MEMORY,sizeof *p);
    if(!p)return NULL;
    p->entry=entry;p->arg=arg;
    p->fiber=CreateFiberEx(16384,reserve,FIBER_FLAG_FLOAT_SWITCH,enter_context,p);
    if(!p->fiber){HeapFree(GetProcessHeap(),0,p);return NULL;}
    p->next=contexts;contexts=p;return p;
}
int jp_context_switch(struct jp_context *target)
{
    int rc=access_context();if(rc)return rc;
    if(target&&(!known(target)||target->finished))return 1;
    if(current==target)return 1;
    struct jp_context *previous=current;current=target;
    SwitchToFiber(target?target->fiber:root);
    current=previous;return 0;
}
int jp_context_destroy(struct jp_context *target)
{
    int rc=access_context();if(rc)return rc;
    if(!target||!known(target))return 1;
    if(current==target)return 2;
    struct jp_context **at=&contexts;while(*at!=target)at=&(*at)->next;
    *at=target->next;DeleteFiber(target->fiber);HeapFree(GetProcessHeap(),0,target);return 0;
}
int jp_context_finished(struct jp_context *target)
{if(access_context()||!target||!known(target))return -1;return target->finished;}
int jp_context_shutdown(void)
{
    int rc=access_context();if(rc)return rc;
    if(current||contexts||!IsThreadAFiber()||GetCurrentFiber()!=root)return 2;
    if(converted&&!ConvertFiberToThread())return 4;
    root=NULL;owner=0;converted=0;return 0;
}
