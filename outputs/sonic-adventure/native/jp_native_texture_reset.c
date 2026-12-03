/* Checked native adaptation of complete SDK texture teardown. The table,
 * borrowed-table identity and standalone print surface remain owned/live.
 * Return 2 for active consumers, 3 for inconsistent records, 4 for retirement
 * failure. No mutation occurs before the complete record preflight succeeds. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#undef TRUE
#undef FALSE
#include "jp_native_assets.h"
#include "jp_native_textures.h"
#include "jp_native_character_exit.h"
#include <kamui.h>
#include <string.h>
#include "ninja/njtexmem.h"
int jp_regular_activity(void);
int jp_asset_loader_activity(void);
int jp_sdk_cache_can_free(const void *);
int jp_sdk_cache_free(void *);

__declspec(dllexport) int jp_texture_reset_checked(void)
{
    if(jp_assets_status()||jp_memory_status()||jp_textures_status())return 2;
    struct jp_asset_info assets;struct jp_character_exit_info character;
    if(jp_assets_snapshot(&assets)||jp_character_exit_snapshot(&character))return 2;
    if(jp_regular_activity()||jp_asset_loader_activity()||assets.pending_refs||assets.decoded_bytes||
       assets.resident_refs||character.users||character.partial)return 2;
    for(Uint32 i=0;i<_nj_texmemsize;i++){
        NJS_TEXMEMLIST *r=&_nj_texmemlist[i];Uint32 flags=r->texaddr;
        if(flags&~(TEXMEM_LOADED|TEXMEM_CACHED|TEXMEM_UNK_4))return 3;
        if((flags&TEXMEM_LOADED)&&!jp_texture_surface_owned(&r->texinfo.texsurface))return 3;
        if(flags&TEXMEM_CACHED){
            if(jp_sdk_cache_can_free(r->texinfo.texaddr))return 3;
            for(Uint32 j=0;j<i;j++)if((_nj_texmemlist[j].texaddr&TEXMEM_CACHED)&&
                _nj_texmemlist[j].texinfo.texaddr==r->texinfo.texaddr)return 3;
        }
    }
    for(Uint32 i=0;i<_nj_texmemsize;i++){
        NJS_TEXMEMLIST *r=&_nj_texmemlist[i];Uint32 flags=r->texaddr;
        if(!flags)continue;
        if((flags&TEXMEM_LOADED)&&kmFreeTexture((PKMSURFACEDESC)&r->texinfo.texsurface)!=KMSTATUS_SUCCESS)return 4;
        if((flags&TEXMEM_CACHED)&&jp_sdk_cache_free(r->texinfo.texaddr))return 4;
        njFreeTexMemList(r);
        if(jp_textures_status())return 4;
    }
    _nj_current_texture=UINT32_MAX;
    memset(&_nj_tex_err_surface,0,sizeof _nj_tex_err_surface);
    return 0;
}
/* The original void SDK interface cannot report a rejected reset. Checked
 * callers can recover; legacy dispatch stops instead of continuing unsafely. */
void njExitTexture(void)
{if(jp_texture_reset_checked())ExitProcess(76);}
