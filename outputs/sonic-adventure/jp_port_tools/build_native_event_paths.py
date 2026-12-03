"""Link unchanged original event path movement and connected ground fixtures."""
import argparse,copy,hashlib,json,re,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from native_movie_plan import PIN
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';raw={}
    for n in ('src/event/event.c','src/player/player.c'):
        raw[n]=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+n]);assert raw[n]==(u/n).read_bytes()
    event=raw['src/event/event.c'];bodies={n:function(event,n) for n in ('angles_to_zxy','event_paths_step')}
    link=b['ground_world_build']['command'][:]
    providers=[arg for arg in link if arg.endswith('.obj') and any(s['section']>0 and s['name']=='player_motion' for s in coff_symbols(Path(arg)))]
    declaration=b'' if providers else re.search(rb'^struct task_motion \*player_motion\[PLAYER_COUNT\];',raw['src/player/player.c'],re.M).group()+b'\n'
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    src=d/'external_event_paths.c';src.write_bytes(event[:event.index(b"/* each actor's collision sphere")]+declaration+b'\n'.join(bodies.values()))
    oldcmd=b['ground_world_build']['compile_command'];oldsrc=Path(oldcmd[oldcmd.index('-c')+1]);assert sha(oldsrc)==b['ground_world_build']['generated_source_sha256']
    ground=d/'external_ground_world.c';ground.write_bytes(b'#define JP_TEST_EVENT_PATHS 1\n#include "event/event.h"\n'+oldsrc.read_bytes())
    sources=[src,r/'outputs/sonic-adventure/native/jp_native_fraction.c',r/'outputs/sonic-adventure/native/test_native_event_paths.c',ground]
    commands=[];objects=[]
    for source in sources:
        obj=d/(source.stem+'.obj');cmd=b['event_queues_build']['compile_commands'][0][:]
        cmd[cmd.index('-c')+1]=str(source);cmd[cmd.index('-o')+1]=str(obj)
        run=subprocess.run(cmd,capture_output=True);(d/(source.stem+'.log')).write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
        commands.append(cmd);objects.append(obj)
    oldobj=oldcmd[oldcmd.index('-o')+1];assert link.count(oldobj)==1;link[link.index(oldobj)]=str(objects[-1])
    for obj in objects[:-1]:link.insert(link.index('-o'),str(obj))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in ('event_paths_step','jp_test_event_paths','jp_test_event_paths_checks'):link+=['-Xlinker','/export:'+n]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['event_paths_build']=dict(command=link,compile_commands=commands,original_bodies_sha256={n:hashlib.sha256(v).hexdigest() for n,v in bodies.items()},player_motion_existing_providers=providers,player_motion_owner=str(objects[0]) if not providers else providers,authored_source_sha256={str(p.relative_to(r)):sha(p) for p in sources[1:3]+[r/'outputs/sonic-adventure/native/test_native_ground_world.h']},runtime_verified=False,private_only=True)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original event paths linked with connected ground and shared player motion storage.')
if __name__=='__main__':main()
