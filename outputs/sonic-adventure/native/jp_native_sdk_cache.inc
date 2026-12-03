/* Checked borrowed-buffer boundary around the original cache ring allocator.
 * Caller retains writable aligned storage until successful close. Errors:
 * 1 argument, 2 state/live allocations, 3 thread, 4 capacity. */
static DWORD cache_thread;
static uint32_t cache_live;
static int cache_status;
static int cache_error(int value){cache_status=value;return value;}
__declspec(dllexport) int jp_sdk_cache_status(void){return cache_thread&&cache_thread!=GetCurrentThreadId()?3:cache_status;}
__declspec(dllexport) uint32_t jp_sdk_cache_live(void){return cache_thread==GetCurrentThreadId()?cache_live:0;}
__declspec(dllexport) int jp_sdk_cache_initialize(void *buffer,uint32_t bytes)
{
    if(cache_thread&&cache_thread!=GetCurrentThreadId())return 3;
    if(cache_live)return cache_error(2);
    if(!buffer||((uintptr_t)buffer&31)||bytes<64||(bytes&31)||bytes>INT32_MAX||bytes>UINTPTR_MAX-(uintptr_t)buffer)return cache_error(1);
    original_cache_init(buffer,bytes);cache_thread=GetCurrentThreadId();return cache_error(0);
}
__declspec(dllexport) void *jp_sdk_cache_allocate(uint32_t bytes)
{
    if(cache_thread&&cache_thread!=GetCurrentThreadId())return NULL;
    if(!cache_thread){cache_error(2);return NULL;}
    if(bytes>INT32_MAX-63u){cache_error(1);return NULL;}
    void *out=original_cache_malloc(bytes);
    if(!out){cache_error(4);return NULL;}
    cache_live++;cache_error(0);return out;
}
/* Read-only preflight: even rejection preserves the latched status and count. */
__declspec(dllexport) int jp_sdk_cache_can_free(const void *pointer)
{
    if(cache_thread&&cache_thread!=GetCurrentThreadId())return 3;
    if(!cache_thread)return 2;
    /* Compare with known block starts before dereferencing a caller pointer. */
    for(struct block *p=ring.next;p!=&ring;p=p->next){
        if((Uint8 *)p+BLOCK_HEADER==pointer){
            return p->taken?0:1;
        }
    }
    return 1;
}
__declspec(dllexport) int jp_sdk_cache_free(void *pointer)
{
    int rc=jp_sdk_cache_can_free(pointer);
    if(rc==3)return rc;
    if(rc)return cache_error(rc);
    original_cache_free(pointer);cache_live--;return cache_error(0);
}
__declspec(dllexport) int jp_sdk_cache_close(void)
{
    if(cache_thread&&cache_thread!=GetCurrentThreadId())return 3;
    if(cache_live)return cache_error(2);
    cache_thread=0;memset(&ring,0,sizeof ring);first=NULL;return cache_error(0);
}
__declspec(dllexport) void njInitCacheTextureBuffer(Sint8 *buffer,Uint32 bytes){(void)jp_sdk_cache_initialize(buffer,bytes);}
__declspec(dllexport) void *njCacheTextureMalloc(Uint32 bytes){return jp_sdk_cache_allocate(bytes);}
__declspec(dllexport) void njCacheTextureFree(void *pointer){(void)jp_sdk_cache_free(pointer);}
