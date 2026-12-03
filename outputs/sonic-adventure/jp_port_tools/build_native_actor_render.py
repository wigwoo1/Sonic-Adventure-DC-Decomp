"""Attach per-model production bounds/retention to original event actor steps."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    actor=base/'actor_rz.c';assert sha(actor)==b['event_actor_build']['generated_source_sha256']['actor_rz.c']
    original=json.loads((r/'work/sonic-adventure/jp-native-model-runtime-rz-v5/build_verification.json').read_bytes());cmd=original['commands'][0]['command'][:]
    source=Path(next(x for x in cmd if x.startswith('-DJP_MODEL_SOURCE=')).split('=',1)[1].strip('"'));assert sha(source)==original['model_generated_source_sha256']
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle);commands=[]
    def run(command,name):
        done=subprocess.run(command,capture_output=True);(d/(name+'.log')).write_bytes(done.stderr);assert done.returncode==0,done.stderr.decode();commands.append(command)
    renamed=d/'actor_rz_guarded.c';raw=actor.read_bytes();needle=b'void event_actor_step(struct task *task)\n{';assert raw.count(needle)==1
    renamed.write_bytes(raw.replace(needle,b'void jp_actor_original_step(struct task *task)\n{'))
    model=d/'model_guarded.c';probe=r/'outputs/sonic-adventure/jp_port_tools/model_diagnostic_probe.c'
    assert sha(probe)==original['authored_source_sha256'][probe.relative_to(r).as_posix()]
    model.write_bytes(probe.read_bytes()+b'\nint jp_actor_model_skip(int unculled){return event_skipping || (!unculled && !FRAME_DRAWS());}\n')
    model_cmd=cmd[:];old_model=model_cmd[model_cmd.index('-o')+1];model_obj=d/'model_guarded.obj'
    model_cmd[model_cmd.index('-c')+1]=str(model);model_cmd[model_cmd.index('-o')+1]=str(model_obj)
    model_cmd[1:1]=['-Ddraw_model=jp_model_raw_draw','-Ddraw_model_nested=jp_model_raw_nested','-Ddraw_model_unculled=jp_model_raw_unculled'];run(model_cmd,'model_guarded')
    sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')];objects=[]
    for src in (renamed,r/'outputs/sonic-adventure/native/jp_native_actor_render.c'):
        obj=d/(src.stem+'.obj');run(sdk+['-Wno-missing-braces','-c',str(src),'-o',str(obj)],src.stem);objects.append(obj)
    link=b['event_actor_build']['command'][:];old_actor=str(base/'actor_rz.obj')
    assert link.count(old_actor)==1 and link.count(old_model)==1;link[link.index(old_actor)]=str(objects[0]);link[link.index(old_model)]=str(model_obj);link.insert(link.index('-o'),str(objects[1]));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]));run([link[0],'@'+str(rsp)],'link')
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['actor_render_build']=dict(command=link,commands=commands,original_model_source_sha256=sha(source),original_actor_RZ_source_sha256=sha(actor),adaptation='Rename original three model entries and actor step definition; actor factory retains guarded callback; original numerical bodies untouched.',source_sha256={str(p.relative_to(r)):sha(p) for p in [r/'outputs/sonic-adventure/native/jp_native_actor_render.c',r/'outputs/sonic-adventure/native/jp_native_actor_render.h']},runtime_verified=False,private_only=True)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Automatic guarded actor/model entries linked; original model arithmetic retained.')
if __name__=='__main__':main()
