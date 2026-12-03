#ifndef JP_NATIVE_SCHEDULER_H
#define JP_NATIVE_SCHEDULER_H
#include <stddef.h>
struct jp_thread;
/* Native scheduler API; game ABI integration pending.
 * Allocator callbacks must outlive scheduler; allocations are zeroed here.
 * NULL parent appends to root. Handles expire on completion/destruction. */
int jp_scheduler_initialize(void *(*allocate)(size_t),void (*release)(void *));
int jp_scheduler_step(void);
int jp_scheduler_shutdown(void);
struct jp_thread *jp_scheduler_create(struct jp_thread *parent,void (*entry)(void *),void *arg,size_t bytes);
/* Original ring semantics: inserting before its head appends to that ring;
 * the parent's selected first child is unchanged. */
struct jp_thread *jp_scheduler_insert_before(struct jp_thread *before,void (*entry)(void *),void *arg,size_t bytes);
int jp_scheduler_destroy(struct jp_thread *thread);
/* Destroying current or its ancestor transfers to root for reclamation and
 * never returns on success. Destructors cannot mutate the scheduler tree. */
int jp_scheduler_restart(struct jp_thread *thread,void (*entry)(void *),void *arg);
int jp_scheduler_yield(void);
void *jp_scheduler_data(struct jp_thread *thread);
struct jp_thread *jp_scheduler_current(void);
int jp_scheduler_destructor(struct jp_thread *thread,void (*destroy)(void));
#endif
