#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <string.h>
#include "jp_native_context.h"
#include "jp_native_scheduler.h"
struct jp_thread {
    struct jp_thread *next,*prev,*parent,*child,*all;
    struct jp_context *context;
    void (*destructor)(void);
    struct jp_thread_state state;
};
static struct jp_thread root,root_children,*current,*all;
static void *(*allocate_memory)(size_t);
static void (*release_memory)(void *);
static DWORD owner;
static int stepping,closing;
static struct jp_thread *pending_destroy;
static struct jp_context *pending_restart;
static void (*identity_observer)(struct jp_thread *);
static void select_current(struct jp_thread *p)
{current=p;if(identity_observer)identity_observer(p?p:&root);}
static int access_scheduler(void){return !owner?2:owner!=GetCurrentThreadId()?3:0;}
static int known(struct jp_thread *p){for(struct jp_thread *q=all;q;q=q->all)if(p==q)return 1;return 0;}
static struct jp_thread *after(struct jp_thread *p)
{
    while(p!=&root){
        if(p==&root_children)return root.child;
        if(p->next!=p->parent->child)return p->next;
        p=p->parent;
    }
    return NULL;
}
static void retire(struct jp_thread *p)
{
    while(p->child)retire(p->child);
    if(p->destructor){struct jp_thread *saved=current;select_current(p);p->destructor();select_current(saved);}
    if(p->parent->child==p)p->parent->child=p->next==p?NULL:p->next;
    p->prev->next=p->next;p->next->prev=p->prev;
    struct jp_thread **at=&all;while(*at!=p)at=&(*at)->all;*at=p->all;
    if(jp_context_destroy(p->context))ExitProcess(81);
    release_memory(p);
}
int jp_scheduler_initialize(void *(*a)(size_t),void (*f)(void *))
{
    if(owner)return owner==GetCurrentThreadId()?2:3;
    if(!a||!f)return 1;
    int rc=jp_context_initialize();if(rc)return rc;
    memset(&root,0,sizeof root);memset(&root_children,0,sizeof root_children);
    root_children.parent=&root;allocate_memory=a;release_memory=f;
    current=NULL;all=NULL;pending_destroy=NULL;pending_restart=NULL;owner=GetCurrentThreadId();return 0;
}
int jp_scheduler_reset_empty(void)
{
    int rc=access_scheduler();if(rc)return rc;
    if(stepping||closing||all)return 2;
    memset(&root.state,0,sizeof root.state);return 0;
}
int jp_scheduler_is_initialized(void){return owner!=0;}
struct jp_thread *jp_scheduler_root(void){return access_scheduler()?NULL:&root;}
int jp_scheduler_observe_current(void (*observer)(struct jp_thread *))
{
    int rc=access_scheduler();if(rc)return rc;if(stepping||closing)return 2;
    identity_observer=observer;if(observer)observer(current?current:&root);return 0;
}
static struct jp_thread *create_at(struct jp_thread *parent,void (*entry)(void *),void *arg,size_t bytes)
{
    if(access_scheduler()||closing||!entry||bytes>SIZE_MAX-sizeof(struct jp_thread))return NULL;
    struct jp_thread *p=allocate_memory(sizeof *p+bytes);if(!p)return NULL;
    memset(p,0,sizeof *p+bytes);
    p->context=jp_context_create(entry,arg,1024*1024);
    if(!p->context){release_memory(p);return NULL;}
    p->parent=parent;
    if(!parent->child){parent->child=p;p->next=p->prev=p;}
    else {struct jp_thread *head=parent->child;p->next=head;p->prev=head->prev;head->prev->next=p;head->prev=p;}
    p->all=all;all=p;return p;
}
struct jp_thread *jp_scheduler_create(struct jp_thread *parent,void (*entry)(void *),void *arg,size_t bytes)
{
    if(access_scheduler()||(parent&&!known(parent)))return NULL;
    return create_at(parent?parent:&root,entry,arg,bytes);
}
struct jp_thread *jp_scheduler_create_root_child(void (*entry)(void *),void *arg,size_t bytes)
{return create_at(&root_children,entry,arg,bytes);}
struct jp_thread *jp_scheduler_insert_before(struct jp_thread *before,void (*entry)(void *),void *arg,size_t bytes)
{
    if(access_scheduler()||closing||!before||!known(before))return NULL;
    struct jp_thread *parent=before->parent;
    struct jp_thread *p=create_at(parent,entry,arg,bytes);
    if(!p)return NULL;
    p->prev->next=p->next;p->next->prev=p->prev;
    p->next=before;p->prev=before->prev;before->prev->next=p;before->prev=p;
    /* The game's root is a sentinel in its sibling ring. Child rings instead
     * have a separately selected head that insertion must preserve. */
    if(parent==&root&&root.child==before)root.child=p;
    return p;
}
int jp_scheduler_step(void)
{
    int rc=access_scheduler();if(rc)return rc;if(stepping||closing)return 2;
    stepping=1;struct jp_thread *p=root_children.child?root_children.child:root.child;
    while(p){
        select_current(p);rc=jp_context_switch(p->context);select_current(NULL);
        if(rc)break;
        if(pending_restart){
            if(jp_context_destroy(p->context))ExitProcess(83);
            p->context=pending_restart;pending_restart=NULL;continue;
        }
        if(pending_destroy){
            struct jp_thread *victim=pending_destroy,*next=after(victim);
            pending_destroy=NULL;closing=1;retire(victim);closing=0;p=next;continue;
        }
        if(jp_context_finished(p->context)==1){struct jp_thread *next=after(p);closing=1;retire(p);closing=0;p=next;}
        else p=p->child?p->child:after(p);
    }
    stepping=0;return rc;
}
int jp_scheduler_yield(void)
{int rc=access_scheduler();if(rc)return rc;if(!stepping||!current||closing)return 2;return jp_context_switch(NULL);}
int jp_scheduler_restart(struct jp_thread *p,void (*entry)(void *),void *arg)
{
    int rc=access_scheduler();if(rc)return rc;if(closing)return 2;
    if(!p)p=current;
    if(!p||!known(p)||!entry)return 1;
    struct jp_context *replacement=jp_context_create(entry,arg,1024*1024);
    if(!replacement)return 4;
    if(p==current){
        pending_restart=replacement;
        if(jp_context_switch(NULL))ExitProcess(83);
        ExitProcess(83);
    }
    rc=jp_context_destroy(p->context);
    if(rc){jp_context_destroy(replacement);return rc;}
    p->context=replacement;return 0;
}
int jp_scheduler_destroy(struct jp_thread *p)
{
    int rc=access_scheduler();if(rc)return rc;
    if(closing)return 2;
    if(!p||!known(p))return 1;
    for(struct jp_thread *q=current;q&&q!=&root;q=q->parent){
        if(q==p){
            pending_destroy=p;
            if(jp_context_switch(NULL))ExitProcess(82);
            /* Root reclaims the entire subtree; this stack cannot resume. */
            ExitProcess(82);
        }
    }
    closing=1;retire(p);closing=0;return 0;
}
int jp_scheduler_destroy_all(void)
{
    int rc=access_scheduler();if(rc)return rc;if(closing)return 2;
    while(root.child){rc=jp_scheduler_destroy(root.child);if(rc)return rc;}
    return 0;
}
void *jp_scheduler_data(struct jp_thread *p)
{if(access_scheduler())return NULL;if(!p)p=current;return p&&known(p)?p+1:NULL;}
struct jp_thread_state *jp_scheduler_state(struct jp_thread *p)
{
    if(access_scheduler())return NULL;
    if(!p)p=current;
    if(!p||p==&root)return &root.state;
    return known(p)?&p->state:NULL;
}
struct jp_thread *jp_scheduler_current(void){return access_scheduler()?NULL:current;}
int jp_scheduler_destructor(struct jp_thread *p,void (*destroy)(void))
{int rc=access_scheduler();if(rc)return rc;if(closing)return 2;if(!p)p=current;if(!p||!known(p))return 1;p->destructor=destroy;return 0;}
int jp_scheduler_shutdown(void)
{
    int rc=access_scheduler();if(rc)return rc;if(stepping||closing)return 2;
    closing=1;while(root_children.child)retire(root_children.child);
    while(root.child)retire(root.child);closing=0;
    rc=jp_context_shutdown();if(rc)return rc;
    if(identity_observer)identity_observer(NULL);identity_observer=NULL;
    owner=0;allocate_memory=NULL;release_memory=NULL;return 0;
}
