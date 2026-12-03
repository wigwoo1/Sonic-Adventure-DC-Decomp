"""Connect original actor factory/step with current task, world and shadow owners."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from native_movie_plan import PIN
from rewrite_sprite_float_operations import rewrite

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':src/event/event.c']);assert raw==(u/'src/event/event.c').read_bytes()
    names=['event_actor_create','event_actor_step'];bodies={n:function(raw,n) for n in names}
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    external=d/'external_event_actor.c';external.write_bytes(b'#include "jp_native_sprite_numeric.h"\n'+raw[:raw.index(b'void event_alloc(')]+b'\n'.join(bodies.values()))
    sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')];commands=[]
    def run(cmd,name):
        done=subprocess.run(cmd,capture_output=True);(d/(name+'.log')).write_bytes(done.stderr);assert done.returncode==0,done.stderr.decode();commands.append(cmd);return done.stdout
    flat=d/'actor_flat.c';flat.write_bytes(run(sdk+['-E','-P',str(external)],'preprocess'))
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'))
    adapted,stats=rewrite(flat.read_bytes(),tree,names);rz=d/'actor_rz.c';rz.write_bytes(adapted)
    oldcmd=b['event_paths_build']['compile_commands'][-1];oldsrc=Path(oldcmd[oldcmd.index('-c')+1]);oldobj=oldcmd[oldcmd.index('-o')+1]
    ground=d/'external_ground_actor.c';ground.write_bytes(oldsrc.read_bytes()+b'\n#include "test_native_event_actor.h"\n')
    actor_obj=d/'actor_rz.obj';run(sdk+['-Wno-missing-braces','-c',str(rz),'-o',str(actor_obj)],'actor_rz')
    ground_obj=d/'ground_actor.obj';cmd=oldcmd[:];cmd[cmd.index('-c')+1]=str(ground);cmd[cmd.index('-o')+1]=str(ground_obj);run(cmd,'ground_actor')
    link=b['shadow_build']['command'][:];assert link.count(oldobj)==1;link[link.index(oldobj)]=str(ground_obj);link.insert(link.index('-o'),str(actor_obj));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    # One existing transport owner, rebuilt with monotonic frame reservations.
    queue_proof=json.loads((r/'work/sonic-adventure/jp-native-vertex-lists-v1/verification.json').read_bytes())
    queue_cmd=queue_proof['commands'][0]['command'][:];old_queue=queue_cmd[queue_cmd.index('-o')+1]
    queue_obj=d/'vertex_lists.obj';queue_cmd[queue_cmd.index('-o')+1]=str(queue_obj);run(queue_cmd,'vertex_lists')
    assert link.count(old_queue)==1;link[link.index(old_queue)]=str(queue_obj)
    for n in names+['jp_test_event_actor','jp_test_event_actor_checks','jp_test_event_actor_scene']:link+=['-Xlinker','/export:'+n]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]));run([link[0],'@'+str(rsp)],'link')
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    fixture=r/'outputs/sonic-adventure/native/test_native_event_actor.h'
    out['event_actor_build']=dict(command=link,commands=commands,original_bodies_sha256={n:hashlib.sha256(body).hexdigest() for n,body in bodies.items()},original_actor_shape_prefix_sha256=hashlib.sha256(raw[:raw.index(b'void event_alloc(')]).hexdigest(),float_rewrite=stats,previous_ground_source_sha256=sha(oldsrc),previous_ground_object_sha256=sha(Path(oldobj)),fixture_sha256=sha(fixture),monotonic_reservation_queue_source_sha256=sha(r/'outputs/sonic-adventure/native/jp_native_queue.c'),queue_header_sha256=sha(r/'outputs/sonic-adventure/native/jp_native_queue.h'),generated_source_sha256={str(s.relative_to(d)):sha(s) for s in [external,rz,ground]},runtime_verified=False,private_only=True)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original event actor factory and step linked with current world/task/shadow owners.')
if __name__=='__main__':main()
