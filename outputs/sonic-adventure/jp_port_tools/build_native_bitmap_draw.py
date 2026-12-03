"""Link the original bitmap drawing routine against existing render services."""
import argparse,copy,hashlib,json,re,shutil,subprocess
from build_native_texture_runtime import function
from native_movie_plan import PIN
from pathlib import Path
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    audit=r/'work/sonic-adventure/jp-native-bitmap-draw-audit-v3'
    proof=json.loads((audit/'inventory.json').read_bytes());obj=audit/'story.obj'
    assert sha(obj)==proof['object_sha256']
    upstream=r/'work/sonic-adventure/reshaped-sonic-adventure-review'
    raw=subprocess.check_output(['git','-C',str(upstream),'show',PIN+':sdk/ninja/njTexture.c'])
    assert raw==(upstream/'sdk/ninja/njTexture.c').read_bytes()
    original=function(raw,'njSetTextureNum');body=original.replace(b'NJS_TEXMEMLIST *texmemlist;',b'const NJS_TEXMEMLIST *texmemlist;')
    old=b'(NJS_TEXMEMLIST *)_nj_current_texlist->textures[n].texaddr'
    assert old in body;body=body.replace(old,b'jp_renderer_texture_lookup(_nj_current_texlist, n)')
    body=body.replace(b'    if (texmemlist->globalIndex',b'    if (!texmemlist) return -1;\n    if (texmemlist->globalIndex',1)
    constants=[re.search(rb'^#define '+name+rb' [^\r\n]+',raw,re.M).group() for name in (b'TSP_UV_SIZE',b'TEXTURE_ADDRESS_MASK',b'TEXTURE_ADDRESS_MAX')]
    source=d/'external_texture_number.c';source.write_bytes(b'#include "jp_native_textures.h"\n#include <kamui.h>\n#include "ninja/njkamui.h"\n'+b'\n'.join(constants)+b'\n'+body)
    selected=d/'texture_number.obj';compile=proof['compile_command'][:]
    compile[compile.index('-c')+1]=str(source);compile[compile.index('-o')+1]=str(selected);compile.insert(1,'-I'+str(r/'outputs/sonic-adventure/native'))
    run=subprocess.run(compile,capture_output=True);(d/'selector_compile.log').write_bytes(run.stdout+run.stderr)
    assert run.returncode==0 and not run.stdout and not run.stderr
    cmd=b['stage_stop_build']['command'][:]
    cmd.insert(cmd.index('-o'),str(selected))
    cmd.insert(cmd.index('-o'),str(obj))
    cmd[cmd.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    cmd += ['-Xlinker','/export:bitmap_draw','-Xlinker','/export:njSetTextureNum']
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in cmd[1:]))
    run=subprocess.run([cmd[0],'@'+str(rsp)],capture_output=True)
    (d/'link.log').write_bytes(run.stdout+run.stderr)
    assert run.returncode==0 and not run.stdout and not run.stderr
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['bitmap_draw_build']={'command':cmd,'exit_code':run.returncode,'builder_sha256':sha(__file__),'original_object_sha256':sha(obj),'selector_original_sha256':hashlib.sha256(original).hexdigest(),'selector_generated_sha256':sha(source),'selector_compile_command':compile,'private_only':True,'runtime_verified':False}
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n')
    print('Original bitmap drawing linked against existing render services.')
if __name__=='__main__':main()
