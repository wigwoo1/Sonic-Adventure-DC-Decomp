"""Build the original regular manager with native lifetime/error adaptations."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','upstream','baseline','inputs','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,u,base,inputs,d=(getattr(a,n).resolve() for n in ('workspace','upstream','baseline','inputs','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());v=json.loads((inputs/'inputs.json').read_bytes())
    assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    original=(u/'src/system/texture.c').read_bytes()
    assert sha(u/'src/system/texture.c')==v['source_sha256']['src/system/texture.c']
    d.mkdir();parts=['#define WIN32_LEAN_AND_MEAN\n#include <windows.h>\n#undef TRUE\n#undef FALSE\n#include "jp_native_assets.h"\n#include "jp_native_textures.h"\n#include <string.h>\n#ifndef NULL\n#define NULL ((void *)0)\n#endif\n']
    for row in v['lists']:
        name=row['name'];parts.append('static NJS_TEXNAME '+name+'_names[]={\n')
        for item in row['names']:
            assert item['flags']==item['initial_handle']==0
            parts.append('{'+json.dumps(item['filename'])+',0,0},\n')
        parts.append('};\nNJS_TEXLIST '+name+'={'+name+'_names,'+str(row['count'])+'};\n')
    tables=original[original.index(b'static struct texture_pvm regular_pvms[]'):original.index(b'Sint8 character_users')]
    parts.append('struct texture_pvm {char *name;NJS_TEXLIST *texlist;};\n'+tables.decode())
    parts.append('''
enum {SLOT_REGULAR=0};
static NJS_TEXLIST *texlist_slots[5],*regular_texlists[32];
static int regular_busy,regular_error;
int jp_assets_load_texture_file(const char *,NJS_TEXLIST *);
void texture_load_pvm(char *,NJS_TEXLIST *);
static int ready(void){return jp_assets_status()||jp_memory_status()||jp_textures_status();}
static int occupied(void){if(texlist_slots[0])return 1;for(unsigned i=0;i<32;i++)if(regular_texlists[i])return 1;return 0;}
/* Pure same-thread preflight; do not call asset_ready from its own guard. */
int jp_regular_activity(void){return regular_busy||occupied();}
#define texture_load_regular original_regular_load
#define texture_release_regular original_regular_release
#define texture_load_pvm(n,l) do {texture_load_pvm(n,l);if(ready()){regular_error=1;return;}} while(0)
#define njLoadTexture(l) do {if(jp_assets_load_texture_file("AL_BARRIA.PVR",l)<0){regular_error=1;return;}} while(0)
#define njReleaseTexture(l) do {if(jp_pvm_release_loaded(l)<0){regular_error=1;return;}} while(0)
''')
    load=function(original,'texture_load_regular').decode();release=function(original,'texture_release_regular').decode()
    assert load.count('            *list = texlist;')==1
    load=load.replace('            *list = texlist;','            list++;')
    anchor='while (texlist != NULL) {';assert load.count(anchor)==1
    load=load.replace(anchor,anchor+'\n            *list = texlist; /* Retain failed destination for cleanup. */')
    anchor='for (texlist = regular_texlists; *texlist != NULL; texlist++) {';assert release.count(anchor)==1
    release=release.replace(anchor,'for (texlist = regular_texlists; texlist < regular_texlists + 32; texlist++) {\n        if (*texlist == NULL) continue;')
    parts.extend([load,release,'''
#undef texture_load_regular
#undef texture_release_regular
#undef texture_load_pvm
#undef njLoadTexture
#undef njReleaseTexture
__declspec(dllexport) int jp_regular_load(int set){
    if(ready())return 2;if(regular_busy)return 3;if(set<0||set>2)return 1;
    if(occupied())return 2;
    regular_busy=1;regular_error=0;original_regular_load(set);regular_busy=0;return regular_error?4:0;
}
__declspec(dllexport) int jp_regular_release(void){
    if(ready())return 2;if(regular_busy)return 3;
    if(jp_assets_recover_pending())return 4;
    regular_busy=1;regular_error=0;original_regular_release();regular_busy=0;return regular_error?4:0;
}
__declspec(dllexport) unsigned jp_regular_list_count(void){
    if(ready())return 0;unsigned n=texlist_slots[0]!=NULL;for(unsigned i=0;i<32;i++)n+=regular_texlists[i]!=NULL;return n;
}
/* Original void callers cannot propagate errors. Keep the recoverable checked
 * interfaces above; legacy dispatch must stop rather than advance on failure. */
__declspec(dllexport) void texture_load_regular(int set){if(jp_regular_load(set))ExitProcess(75);}
__declspec(dllexport) void texture_release_regular(void){if(jp_regular_release())ExitProcess(75);}
'''])
    source=d/'regular_manager.c';source.write_text('\n'.join(parts))
    compile=b['asset_file_reader_build']['commands'][0]['command'][:]
    asset_compile=compile[:]
    asset_source=Path(asset_compile[asset_compile.index('-c')+1])
    asset_raw=asset_source.read_bytes()
    assert sha(asset_source)==b['asset_file_reader_build']['generated_source_sha256']
    anchor=b'if(assets.data||jp_asset_loader_activity())return JP_ASSET_EXIT_BUSY;'
    assert asset_raw.count(anchor)==1
    asset_raw=asset_raw.replace(anchor,b'if(assets.data||jp_asset_loader_activity()||jp_regular_activity())return JP_ASSET_EXIT_BUSY;')
    anchor=b'int jp_assets_shutdown(void)\n{'
    assert asset_raw.count(anchor)==1
    asset_raw=asset_raw.replace(anchor,anchor+b'\n    if(jp_regular_activity())return JP_ASSET_STATE;')
    asset_source=d/'assets_regular_guard.c'
    asset_source.write_bytes(b'int jp_regular_activity(void);\n'+asset_raw)
    asset_compile[asset_compile.index('-c')+1]=str(asset_source);asset_compile[-1]=str(d/'assets_regular_guard.obj')
    compile[compile.index('-c')+1]=str(source);compile[-1]=str(d/'regular_manager.obj')
    link=b['asset_file_reader_build']['commands'][-1]['command'][:]
    old_asset=b['asset_file_reader_build']['commands'][0]['command'][-1]
    assert link.count(old_asset)==1
    link[link.index(old_asset)]=asset_compile[-1]
    bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    link.insert(link.index('-o'),compile[-1]);link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for row in v['lists']:link.extend(['-Xlinker','/export:'+row['name']+',DATA'])
    commands=[]
    for i,c in enumerate((compile,asset_compile,link)):
        rsp=d/f'build_{i}.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in c[1:])+'\n')
        run=subprocess.run([c[0],'@'+str(rsp)],capture_output=True);log=d/f'build_{i}.log';log.write_bytes(run.stdout+run.stderr)
        commands.append(dict(command=c,exit_code=run.returncode,diagnostic_bytes=log.stat().st_size))
        assert run.returncode==0 and not log.stat().st_size,log.read_text()[-5000:]
    out=copy.deepcopy(b)
    for k,value in b.items():
        if isinstance(value,str) and value.endswith('.dll') and (bundle/Path(value).name).exists():
            out[k]=str(bundle/Path(value).name);out[k+'_sha256']=sha(out[k])
    out['regular_manager_build']=dict(commands=commands,source_sha256=sha(source),inputs_sha256=sha(inputs/'inputs.json'),
        original_source_sha256=sha(u/'src/system/texture.c'),builder_sha256=sha(__file__),runtime_verified=False,
        asset_guard_sha256=sha(asset_source),private_only=True,adaptations=['advance extra-list pointer','retain failed list before load','checked shared-field release','scan released holes on retry','reject parent retirement with regular ownership'])
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original regular manager compiled; runtime qualification pending.')

if __name__=='__main__':main()
