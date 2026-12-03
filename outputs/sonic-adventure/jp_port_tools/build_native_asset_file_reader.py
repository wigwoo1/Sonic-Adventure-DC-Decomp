"""Extend the actual asset owner with bounded uncompressed reading.

Preserve delegated lifetime checks and the existing PRS read implementation.
Combined runtime libraries remain private research artifacts.
"""
import argparse, copy, hashlib, json, shutil, subprocess
from pathlib import Path

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for n in ('workspace','baseline','output'): ap.add_argument('--'+n,type=Path,required=True)
    ap.add_argument('--texture-upload',action='store_true')
    a=ap.parse_args(); r=a.workspace.resolve(); base=a.baseline.resolve(); d=a.output.resolve()
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes())
    assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=next(x['command'][:] for x in b['dispatcher_tail_build']['commands']
              if '-shared' in x['command'] and Path(x['command'][x['command'].index('-o')+1]).name=='jp_native_frames.dll')
    old=next(x for x in link if Path(x).name=='assets_exit_owner.obj')
    recipe=json.loads((Path(old).parent/'build_verification.json').read_bytes())
    compile=next(x['command'][:] for x in recipe['commands'] if '-c' in x['command'] and x['command'][-1]==old)
    original=Path(compile[compile.index('-c')+1]); raw=original.read_bytes()
    assert sha(original) in json.dumps(recipe)
    signature=b'int jp_assets_read_prs(const char *relative,const void **out,size_t *bytes)'
    assert raw.count(signature)==1
    raw=raw.replace(signature,b'static int asset_read_file(const char *relative,const void **out,size_t *bytes,int compressed)')
    anchor=b'    size_t decoded=0,at=0;int prs=prskit_decompress'
    assert raw.count(anchor)==1
    raw=raw.replace(anchor,b'''    if(!compressed){
        assets.busy=0;assets.data=input;assets.info.decoded_bytes=input_bytes;
        assets.info.owned_bytes+=input_bytes;*out=input;*bytes=input_bytes;return JP_ASSET_OK;
    }
'''+anchor)
    raw+=b'''
int jp_assets_read_prs(const char *relative,const void **out,size_t *bytes)
{return asset_read_file(relative,out,bytes,1);}
__declspec(dllexport) int jp_assets_read_file(const char *relative,const void **out,size_t *bytes)
{return asset_read_file(relative,out,bytes,0);}
'''
    extension=r/'outputs/sonic-adventure/native/jp_native_asset_texture_file.inc'
    if a.texture_upload: raw+=b'\n'+extension.read_bytes()
    d.mkdir(); source=d/'assets_file_owner.c'; source.write_bytes(raw)
    compile[compile.index('-c')+1]=str(source); compile[-1]=str(d/'assets_file_owner.obj')
    bundle=d/'runtime-bundle'; shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    link[link.index(old)]=compile[-1]; link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    records=[]
    for i,c in enumerate((compile,link)):
        rsp=d/('command_'+str(i)+'.rsp'); rsp.write_text('\n'.join(json.dumps(x) for x in c[1:])+'\n')
        run=subprocess.run([c[0],'@'+str(rsp)],capture_output=True)
        log=d/('command_'+str(i)+'.log'); log.write_bytes(run.stdout+run.stderr)
        records.append(dict(command=c,exit_code=run.returncode,diagnostic_bytes=log.stat().st_size))
        assert run.returncode==0 and not log.stat().st_size,log.read_text()[-6000:]
    out=copy.deepcopy(b)
    for key,value in b.items():
        if isinstance(value,str) and value.endswith('.dll') and (bundle/Path(value).name).exists():
            out[key]=str(bundle/Path(value).name);out[key+'_sha256']=sha(out[key])
    out['asset_file_reader_build']=dict(commands=records,original_source=str(original),original_source_sha256=sha(original),
        generated_source_sha256=sha(source),replaced_object_sha256=sha(old),builder_sha256=sha(__file__),
        texture_upload_extension_sha256=sha(extension) if a.texture_upload else None,
        private_only=True,runtime_verified=False)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n')
    print('Existing delegated asset owner rebuilt with raw file reading; runtime verification pending.')

if __name__=='__main__':main()
