"""Link authored native mesh height query into the coherent private bundle."""
import argparse, copy, ctypes, hashlib, json, os, shutil, subprocess
from pathlib import Path
from native_movie_plan import PIN

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'): ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args(); r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes())
    assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review'
    originals={}
    for n in ('src/collision/mesh.src','src/collision/mesh.h','src/collision/polygon.h'):
        raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+n])
        assert raw==(u/n).read_bytes(); originals[n]=hashlib.sha256(raw).hexdigest()
    d.mkdir(); bundle=d/'runtime-bundle'; shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    sources=[r/'outputs/sonic-adventure/native'/n for n in ('jp_native_mesh_heights.c','test_native_mesh_heights.c')]
    commands=[]; objects=[]
    for src in sources:
        obj=d/(src.stem+'.obj');cmd=b['event_queues_build']['compile_commands'][0][:]
        cmd[cmd.index('-c')+1]=str(src);cmd[cmd.index('-o')+1]=str(obj)
        run=subprocess.run(cmd,capture_output=True);(d/(src.stem+'.log')).write_bytes(run.stdout+run.stderr)
        assert run.returncode==0,(run.stdout+run.stderr).decode();commands.append(cmd);objects.append(obj)
    link=b['event_queues_build']['command'][:]
    for obj in objects: link.insert(link.index('-o'),str(obj))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in ('polygon_find_heights','jp_test_mesh_heights','jp_test_mesh_heights_checks'):
        link+=['-Xlinker','/export:'+n]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr)
    assert run.returncode==0,(run.stdout+run.stderr).decode()
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():
            out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    with os.add_dll_directory(str(bundle)):
        f=ctypes.CDLL(out['frames_DLL']);f.jp_test_mesh_heights.restype=ctypes.c_int
        f.jp_test_mesh_heights_checks.restype=ctypes.c_int
        results=[f.jp_test_mesh_heights() for _ in range(3)]
        assert results==[0,0,0],results
        checks=f.jp_test_mesh_heights_checks()
    out['mesh_heights_build']=dict(command=link,compile_commands=commands,
        authored_source_sha256={str(p.relative_to(r)):sha(p) for p in sources},
        original_source_sha256=originals,probe_results=results,checks_per_probe=checks,
        assembly_differential_verified=False,event_path_integration_verified=False,
        private_only=True,overall_completion_percent=10)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n')
    print(json.dumps(dict(status='native_mesh_heights_linked',probe_results=results,checks_per_probe=checks)))

if __name__=='__main__': main()
