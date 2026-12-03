/* Included in the existing delegated asset owner after raw-file reading.
 * The checked initial-file path supports one ordinary file name (attr zero).
 * Persistent scratch retains any failed binding for explicit pending recovery.
 * This is not yet the general SDK filename/cache/continuation dispatcher. */
__declspec(dllexport) int jp_assets_load_texture_file(const char *relative,NJS_TEXLIST *out)
{
    int rc=asset_ready();if(rc)return -1;
    if(!out||out->nbTexture!=1||!out->textures||out->textures[0].attr)
        return asset_fail(JP_ASSET_ARGUMENT),-1;
    if(jp_assets_prepare_game(out,assets.scratch,1))return -1;
    const void *data;size_t bytes;
    if(jp_assets_read_file(relative,&data,&bytes))return -1;
    NJS_TEXINFO info;memset(&info,0,sizeof info);info.texaddr=(void *)data;
    assets.scratch[0].filename=&info;
    assets.scratch[0].attr=NJD_TEXATTR_TYPE_MEMORY;
    assets.scratch[0].texaddr=0;
    NJS_TEXLIST loaded={assets.scratch,1};
    int result=jp_memory_load_list(&loaded,data,bytes);
    assets.scratch[0].filename=NULL;
    jp_assets_release_data();
    if(result<0){pending(&loaded);return asset_fail(JP_ASSET_TEXTURE),-1;}
    if(jp_texture_move_names(assets.scratch,out->textures,1)){
        pending(&loaded);return asset_fail(JP_ASSET_TEXTURE),-1;
    }
    /* Destination retains its filename and file-kind identity. The native
     * binding owns the uploaded payload independently of the released view. */
    out->textures[0].attr=0;
    assets.info.transfers++;return 1;
}
