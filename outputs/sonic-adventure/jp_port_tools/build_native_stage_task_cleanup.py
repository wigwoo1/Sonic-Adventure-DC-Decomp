"""Expose original task cleanup from the existing coherent game task object."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    cmd=b['story_helpers_build']['commands'][-1]['command'][:]
    cmd[cmd.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    cmd += ['-Xlinker','/export:task_destroy_levels_0_to_6']
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in cmd[1:]))
    run=subprocess.run([cmd[0],'@'+str(rsp)],capture_output=True)
    (d/'link.log').write_bytes(run.stdout+run.stderr)
    assert run.returncode==0 and not run.stdout and not run.stderr
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['stage_task_cleanup_build']={'command':cmd,'exit_code':run.returncode,'builder_sha256':sha(__file__),'private_only':True,'runtime_verified':False}
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n')
    print('Original stage task cleanup exported from existing task owner.')
if __name__=='__main__':main()
