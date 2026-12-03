"""Link original mouth updates with private generated script data."""
import argparse,copy,hashlib,json,re,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from native_movie_plan import PIN
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','mouth-inputs','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,inputs,d=(getattr(a,n).resolve() for n in ('workspace','baseline','mouth_inputs','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';raw={}
    for n in ('event.c','mouth_scripts.c'):
        raw[n]=subprocess.check_output(['git','-C',str(u),'show',PIN+':src/event/'+n]);assert raw[n]==(u/'src/event'/n).read_bytes()
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    deps={}
    for n in re.findall(rb'#include "event/mouth_scripts/([^"]+)"',raw['mouth_scripts.c']):
        name=n.decode();src=inputs/name;dst=d/'private-includes/event/mouth_scripts'/name;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dst);assert sha(src)==sha(dst);deps[name]=sha(dst)
    names=['event_mouth_start','mouth_next_script','mouth_set_script','event_mouth_step','event_mouth_stop']
    bodies={n:function(raw['event.c'],n) for n in names}
    src=d/'external_event_mouth.c'
    src.write_bytes(raw['event.c'][:raw['event.c'].index(b"/* each actor's collision sphere")]+raw['mouth_scripts.c']+b'\n#define GCC 1\n'+b'\n'.join(bodies.values())+b'\n#include "test_native_event_mouth.h"\n')
    obj=d/'event_mouth.obj';cmd=b['event_queues_build']['compile_commands'][0][:];cmd.insert(1,'-I'+str(d/'private-includes'))
    cmd[cmd.index('-c')+1]=str(src);cmd[cmd.index('-o')+1]=str(obj)
    run=subprocess.run(cmd,capture_output=True);(d/'compile.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    link=b['event_paths_build']['command'][:];link.insert(link.index('-o'),str(obj));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in ['event_mouth_start','event_mouth_step','event_mouth_stop','jp_test_event_mouth','jp_test_event_mouth_checks']:link+=['-Xlinker','/export:'+n]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['event_mouth_build']=dict(command=link,compile_command=cmd,original_bodies_sha256={n:hashlib.sha256(v).hexdigest() for n,v in bodies.items()},private_script_inputs_sha256=deps,fixture_sha256=sha(r/'outputs/sonic-adventure/native/test_native_event_mouth.h'),generated_source_sha256=sha(src),gcc_script_index_bound_enabled=True,runtime_verified=False,private_only=True)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original mouth animation linked; script data remains private.')
if __name__=='__main__':main()
