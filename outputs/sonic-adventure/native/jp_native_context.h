#ifndef JP_NATIVE_CONTEXT_H
#define JP_NATIVE_CONTEXT_H
#include <stddef.h>
struct jp_context;
/* Game-thread-only stack backend. NULL switch target denotes root.
 * Callback return marks completion and resumes root; root must reclaim it.
 * This backend does not implement the game's thread scheduling policy. */
int jp_context_initialize(void);
int jp_context_shutdown(void);
struct jp_context *jp_context_create(void (*entry)(void *),void *arg,size_t reserve);
int jp_context_switch(struct jp_context *target);
int jp_context_destroy(struct jp_context *target);
int jp_context_finished(struct jp_context *target);
#endif
