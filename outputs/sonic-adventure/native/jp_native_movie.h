#ifndef JP_NATIVE_MOVIE_H
#define JP_NATIVE_MOVIE_H
#include <stdint.h>
#ifndef JP_MOVIE_API
#define JP_MOVIE_API __declspec(dllexport)
#endif
typedef int (*jp_movie_provider)(void *context,int list,int *result);
enum jp_movie_error {JP_MOVIE_OK,JP_MOVIE_ARGUMENT,JP_MOVIE_STATE,JP_MOVIE_THREAD,
    JP_MOVIE_REENTRANT,JP_MOVIE_PARENT,JP_MOVIE_PROVIDER,JP_MOVIE_CALLBACK};
struct jp_movie_info {
    uint64_t starts,completions,invocations,failures;
    uint32_t owner_thread,bound,busy,status;
    int32_t provider_error,last_result;
};
/* The creating thread owns calls. The callback and context stay valid until
 * unbound. It must retain the game/System/render owners throughout playback.
 * It returns status separately from the game's result: opening=1,
 * other lists=0 (or -1 for quit). Failed callbacks still restore the original
 * model/frame state and reset the actual movie_request before checked return.
 * No SH-4 overlay or instruction-cache operation runs on the host.
 */
JP_MOVIE_API int jp_movie_bind(jp_movie_provider,void *);
JP_MOVIE_API int jp_movie_play_checked(int,int *);
JP_MOVIE_API int jp_movie_snapshot(struct jp_movie_info *);
/* Legacy game ABI: a failed checked playback exits with code 74, preventing
 * the original dispatcher from interpreting an error as movie completion. */
JP_MOVIE_API int movie_play(int);
#endif
