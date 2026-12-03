#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include "jp_native_movie.h"
#define JP_SYSTEM_API __declspec(dllimport)
#include "jp_native_system.h"

extern int jp_movie_shell(int);
static struct {
    jp_movie_provider callback;
    void *context;
    struct jp_movie_info info;
} movie;

static int failed(int code)
{ movie.info.status=(uint32_t)code; return code; }
static int access_owner(void)
{ return movie.info.owner_thread && movie.info.owner_thread!=GetCurrentThreadId(); }

int jp_movie_bind(jp_movie_provider callback,void *context)
{
    if(access_owner()) return JP_MOVIE_THREAD;
    if(movie.info.busy) return JP_MOVIE_REENTRANT;
    if(!callback && context) return failed(JP_MOVIE_ARGUMENT);
    movie.callback=callback; movie.context=context;
    movie.info.bound=callback!=NULL;
    movie.info.owner_thread=callback?GetCurrentThreadId():0;
    return failed(JP_MOVIE_OK);
}

/* Called only by the adapted original playback shell on the owner thread. */
int jp_movie_invoke(int list)
{
    int result=-2;
    movie.info.invocations++;
    movie.info.provider_error=movie.callback(movie.context,list,&result);
    if(movie.info.provider_error || (list==0?result!=1:(result!=0 && result!=-1))) {
        movie.info.status=JP_MOVIE_CALLBACK;
        return 0;
    }
    return result;
}

int jp_movie_play_checked(int list,int *result)
{
    struct jp_system_info state;
    if(access_owner()) return JP_MOVIE_THREAD;
    if(movie.info.busy) return JP_MOVIE_REENTRANT;
    if(!result || list<0 || list>8) return failed(JP_MOVIE_ARGUMENT);
    if(!movie.callback) return failed(JP_MOVIE_PROVIDER);
    if(jp_system_snapshot(&state) ||
       (state.phase!=JP_SYSTEM_READY && state.phase!=JP_SYSTEM_DELEGATED) || !state.window)
        return failed(JP_MOVIE_PARENT);
    movie.info.busy=1; movie.info.status=0; movie.info.provider_error=0;
    movie.info.starts++;
    int value=jp_movie_shell(list);
    movie.info.busy=0;
    if(movie.info.status) {movie.info.failures++;return (int)movie.info.status;}
    movie.info.last_result=value; movie.info.completions++; *result=value;
    return JP_MOVIE_OK;
}

int jp_movie_snapshot(struct jp_movie_info *out)
{
    if(access_owner()) return JP_MOVIE_THREAD;
    if(!out) return JP_MOVIE_ARGUMENT;
    *out=movie.info; return JP_MOVIE_OK;
}

int movie_play(int list)
{
    int result;
    if(jp_movie_play_checked(list,&result)) ExitProcess(74);
    return result;
}
