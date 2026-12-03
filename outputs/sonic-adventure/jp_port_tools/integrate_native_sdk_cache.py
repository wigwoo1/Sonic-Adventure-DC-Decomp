"""Link the qualified private SDK cache into the existing shared frame owner."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','cache','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,cache,d=(getattr(a,n).resolve() for n in ('workspace','baseline','cache','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());c=json.loads((cache/'build_verification.json').read_bytes())
    proof=json.loads((cache/'verification.json').read_bytes())
    assert sha(cache/'build_verification.json')==proof['build_manifest_sha256']
    assert sha(cache/'sdk_cache.c')==c['generated_sha256'] and sha(b['frames_DLL'])==b['frames_DLL_sha256']
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    compile=c['command'][:];compile[compile.index('-shared')]='-c';compile[compile.index('-o')+1]=str(d/'sdk_cache.obj')
    link=b['regular_manager_build']['commands'][-1]['command'][:]
    link.insert(link.index('-o'),str(d/'sdk_cache.obj'));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    commands=[]
    for i,cmd in enumerate((compile,link)):
        rsp=d/f'build_{i}.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in cmd[1:])+'\n')
        run=subprocess.run([cmd[0],'@'+str(rsp)],capture_output=True);log=d/f'build_{i}.log';log.write_bytes(run.stdout+run.stderr)
        commands.append(dict(command=cmd,exit_code=run.returncode,diagnostic_bytes=log.stat().st_size))
        assert run.returncode==0 and not log.stat().st_size,log.read_text()[-5000:]
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():
            out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['sdk_cache_integration']=dict(commands=commands,cache_manifest_sha256=sha(cache/'build_verification.json'),
        cache_verification_sha256=sha(cache/'verification.json'),builder_sha256=sha(__file__),runtime_verified=False,private_only=True)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('SDK cache linked into shared frame runtime.')
if __name__=='__main__':main()
