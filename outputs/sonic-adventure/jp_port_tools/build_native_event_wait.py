"""Create coherent native event-wait bundle from reviewed original dependency audit."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','audit','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,audit,d=(getattr(a,n).resolve() for n in ('workspace','baseline','audit','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());proof=json.loads((audit/'inventory.json').read_bytes())
    assert sha(b['frames_DLL'])==b['frames_DLL_sha256'] and proof['link_exit_code']==0 and sha(audit/'event_wait.obj')==proof['object_sha256']
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    source=r/'outputs/sonic-adventure/native/test_native_event_wait.c';obj=d/'test_event_wait.obj'
    compile=proof['compile_command'][:];compile[compile.index('-c')+1]=str(source);compile[compile.index('-o')+1]=str(obj)
    run=subprocess.run(compile,capture_output=True);(d/'compile.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    cmd=proof['link_command'][:];cmd.insert(cmd.index('-o'),str(obj));cmd[cmd.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    cmd+=['-Xlinker','/export:jp_test_event_wait_start','-Xlinker','/export:jp_test_event_wait_phase','-Xlinker','/export:jp_test_event_skip_players']
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in cmd[1:]))
    run=subprocess.run([cmd[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['event_wait_build']=dict(command=cmd,compile_command=compile,fixture_sha256=sha(source),audit_sha256=sha(audit/'inventory.json'),private_only=True,runtime_verified=False)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original event waiting and skip dependencies linked with native fixture.')
if __name__=='__main__':main()
