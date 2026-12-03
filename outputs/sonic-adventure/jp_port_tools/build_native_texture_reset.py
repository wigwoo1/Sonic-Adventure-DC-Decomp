"""Link checked reset beside existing record/cache owners; no duplicate state."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--character-adapter',action='store_true')
    for n in ('workspace','upstream','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,u,base,d=(getattr(a,n).resolve() for n in ('workspace','upstream','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    source=r/'outputs/sonic-adventure/native/jp_native_texture_reset.c'
    compile=b['regular_manager_build']['commands'][0]['command'][:]
    compile[compile.index('-c')+1]=str(source);compile[-1]=str(d/'texture_reset.obj');compile.insert(1,'-I'+str(u/'sdk'))
    link=b['sdk_cache_integration']['commands'][-1]['command'][:]
    link.insert(link.index('-o'),compile[-1]);link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    link.extend(['-Xlinker','/export:njExitTexture'])
    recipes=[compile]
    if a.character_adapter:
        character_source=r/'outputs/sonic-adventure/native/jp_native_character_reset.c'
        character_compile=compile[:]
        character_compile[character_compile.index('-c')+1]=str(character_source)
        character_compile[-1]=str(d/'character_reset.obj')
        link.insert(link.index('-o'),character_compile[-1])
        recipes.append(character_compile)
    recipes.append(link)
    commands=[]
    for i,c in enumerate(recipes):
        rsp=d/f'build_{i}.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in c[1:])+'\n')
        run=subprocess.run([c[0],'@'+str(rsp)],capture_output=True);log=d/f'build_{i}.log';log.write_bytes(run.stdout+run.stderr)
        commands.append(dict(command=c,exit_code=run.returncode,diagnostic_bytes=log.stat().st_size));assert run.returncode==0 and not log.stat().st_size,log.read_text()[-5000:]
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['texture_reset_build']=dict(commands=commands,source_sha256=sha(source),builder_sha256=sha(__file__),runtime_verified=False,private_only=True)
    if a.character_adapter:out['texture_reset_build']['character_adapter_sha256']=sha(character_source)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Checked texture reset compiled into existing shared owners.')
if __name__=='__main__':main()
