#ifndef JP_NATIVE_THREAD_INIT_H
#define JP_NATIVE_THREAD_INIT_H
/* Bind the real game's heap before thread_init. Binding is rejected while
 * the scheduler is initialized, including when it happens to be empty. */
int jp_thread_bind_heap(void *(*allocate)(int),void (*release)(void *));
int jp_thread_initialize_checked(void);
#endif
