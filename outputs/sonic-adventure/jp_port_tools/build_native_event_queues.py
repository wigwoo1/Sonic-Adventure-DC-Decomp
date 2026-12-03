"""Add original event allocation/enqueue routines, reusing existing cleanup owners."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from native_movie_plan import PIN

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':src/event/event.c']);assert raw==(u/'src/event/event.c').read_bytes()
    names=['event_alloc','event_motions_add_action','event_motions_add','event_paths_add'];bodies={n:function(raw,n) for n in names}
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    src=d/'external_event_queues.c';src.write_bytes(b'#include "event/event.h"\n#include "system/util.h"\n'+b'\n'.join(bodies.values()))
    fixture=r/'outputs/sonic-adventure/native/test_native_event_queues.c';commands=[];objects=[]
    for source in (src,fixture):
        obj=d/(source.stem+'.obj');cmd=b['event_dialogue_build']['compile_command'][:];cmd[cmd.index('-c')+1]=str(source);cmd[cmd.index('-o')+1]=str(obj)
        run=subprocess.run(cmd,capture_output=True);(d/(source.stem+'.log')).write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode();commands.append(cmd);objects.append(obj)
    link=b['bitmap_cancel_build']['command'][:]
    for obj in objects:link.insert(link.index('-o'),str(obj))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in names+['event_free','event_motions_clear','event_paths_clear','jp_test_event_queues']:link+=['-Xlinker','/export:'+n]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['event_queues_build']=dict(command=link,compile_commands=commands,fixture_sha256=sha(fixture),original_bodies_sha256={n:hashlib.sha256(body).hexdigest() for n,body in bodies.items()},private_only=True,runtime_verified=False)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original event queues linked, preserving cancellation and cleanup owners.')
if __name__=='__main__':main()
